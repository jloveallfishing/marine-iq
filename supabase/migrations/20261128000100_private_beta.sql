create schema marinecast_private;
revoke all on schema marinecast_private from public;
grant usage on schema marinecast_private to authenticated;

create table marinecast_private.accounts (
  user_id uuid primary key references auth.users on delete cascade,
  is_owner boolean not null default false,
  suspended boolean not null default false
);
create table marinecast_private.entitlements (
  user_id uuid primary key references marinecast_private.accounts on delete cascade,
  expires_at timestamptz
);
create table marinecast_private.audit (
  id bigint generated always as identity primary key,
  actor uuid not null,
  action text not null,
  target uuid,
  created_at timestamptz not null default now()
);
create table public.fishing_backups (
  user_id uuid primary key default auth.uid() references marinecast_private.accounts on delete cascade,
  backup jsonb not null check (
    coalesce(backup->>'format' = 'marinecast-backup' and backup->>'version' = '2', false)
    and octet_length(backup::text) <= 10000000
  )
);
alter table public.fishing_backups enable row level security;
revoke all on public.fishing_backups from anon, authenticated;
grant select, insert, update, delete on public.fishing_backups to authenticated;

create function marinecast_private.active() returns boolean
language sql stable security definer set search_path = ''
as $$ select exists(select from marinecast_private.accounts where user_id = auth.uid() and not suspended) $$;
create function marinecast_private.owner_mfa() returns boolean
language sql stable security definer set search_path = ''
as $$ select coalesce(auth.jwt()->>'aal' = 'aal2', false)
  and exists(select from marinecast_private.accounts where user_id = auth.uid() and is_owner and not suspended) $$;
revoke all on function marinecast_private.active(), marinecast_private.owner_mfa() from public;
grant execute on function marinecast_private.active(), marinecast_private.owner_mfa() to authenticated;

create policy account_backup on public.fishing_backups to authenticated
using (user_id = (select auth.uid()) and (select marinecast_private.active()))
with check (user_id = (select auth.uid()) and (select marinecast_private.active()));

create function marinecast_private.provision_account() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  insert into marinecast_private.accounts(user_id) values(new.id);
  return new;
end $$;
revoke all on function marinecast_private.provision_account() from public;
create trigger marinecast_provision_account after insert on auth.users
for each row execute function marinecast_private.provision_account();

create function public.beta_membership() returns jsonb
language sql stable security definer set search_path = '' as $$
  select jsonb_build_object('active', marinecast_private.active(),
    'pro', marinecast_private.active() and exists(select from marinecast_private.entitlements
      where user_id = auth.uid() and (expires_at is null or expires_at > now())),
    'ownerMfa', marinecast_private.owner_mfa())
$$;
revoke all on function public.beta_membership() from public;
grant execute on function public.beta_membership() to authenticated;

create function public.beta_owner_accounts() returns table(user_id uuid, suspended boolean, pro_granted boolean, expires_at timestamptz)
language plpgsql stable security definer set search_path = '' as $$
begin
  if not marinecast_private.owner_mfa() then raise exception 'Owner MFA required' using errcode='42501'; end if;
  return query select a.user_id, a.suspended, e.user_id is not null, e.expires_at
    from marinecast_private.accounts a left join marinecast_private.entitlements e using(user_id);
end $$;

create function public.beta_owner_change(action text, target uuid, expiration timestamptz default null) returns void
language plpgsql security definer set search_path = '' as $$
begin
  if not marinecast_private.owner_mfa() then raise exception 'Owner MFA required' using errcode='42501'; end if;
  case action
    when 'suspend' then
      if not exists(select from marinecast_private.accounts where user_id=target and not is_owner)
      then raise exception 'Only a beta participant can be suspended'; end if;
      update marinecast_private.accounts set suspended=true where user_id=target;
    when 'reinstate' then update marinecast_private.accounts set suspended=false where user_id=target;
    when 'grant-pro' then
      if expiration is not null and expiration <= now() then raise exception 'Expiration must be in the future'; end if;
      insert into marinecast_private.entitlements(user_id,expires_at) values(target,expiration)
        on conflict(user_id) do update set expires_at=excluded.expires_at;
    when 'revoke-pro' then delete from marinecast_private.entitlements where user_id=target;
    when 'invite-request' then
      if target is not null then raise exception 'Unexpected invite target'; end if;
    else raise exception 'Unknown administrative action';
  end case;
  insert into marinecast_private.audit(actor,action,target) values(auth.uid(),action,target);
end $$;

create function public.beta_owner_audit() returns setof marinecast_private.audit
language plpgsql stable security definer set search_path = '' as $$
begin
  if not marinecast_private.owner_mfa() then raise exception 'Owner MFA required' using errcode='42501'; end if;
  return query select * from marinecast_private.audit order by id desc limit 200;
end $$;
revoke all on function public.beta_owner_accounts(), public.beta_owner_change(text,uuid,timestamptz), public.beta_owner_audit() from public;
grant execute on function public.beta_owner_accounts(), public.beta_owner_change(text,uuid,timestamptz), public.beta_owner_audit() to authenticated;

insert into storage.buckets(id,name,public,file_size_limit,allowed_mime_types)
values ('fish-photos','fish-photos',false,8000000,array['image/jpeg','image/webp']);

create table marinecast_private.photos (
  id uuid primary key default gen_random_uuid(),
  species text not null check(length(btrim(species)) > 0),
  object_name text not null unique,
  source_url text not null check(source_url like 'https://%'),
  photographer text not null check(length(btrim(photographer)) > 0),
  license text not null check(length(btrim(license)) > 0),
  reuse_evidence text not null check(length(btrim(reuse_evidence)) > 0),
  created_at timestamptz not null default now()
);
create table marinecast_private.published_photos (
  species text primary key,
  photo_id uuid not null references marinecast_private.photos
);
create function marinecast_private.photo_visible(object_path text) returns boolean
language sql stable security definer set search_path = '' as $$
  select marinecast_private.active() and exists(
    select from marinecast_private.published_photos p join marinecast_private.photos v on v.id=p.photo_id
    where v.object_name=object_path)
$$;
revoke all on function marinecast_private.photo_visible(text) from public;
grant execute on function marinecast_private.photo_visible(text) to authenticated;

create policy owner_upload on storage.objects for insert to authenticated
with check (bucket_id='fish-photos' and (select marinecast_private.owner_mfa()));
create policy private_photo_read on storage.objects for select to authenticated
using (bucket_id='fish-photos' and ((select marinecast_private.owner_mfa()) or marinecast_private.photo_visible(name)));

create function public.beta_photo_stage(species text, object_name text, source_url text, photographer text, license text, reuse_evidence text) returns uuid
language plpgsql security definer set search_path = '' as $$
declare photo uuid;
begin
  if not marinecast_private.owner_mfa() then raise exception 'Owner MFA required' using errcode='42501'; end if;
  if not exists(select from storage.objects o where o.bucket_id='fish-photos' and o.name=beta_photo_stage.object_name)
  then raise exception 'Upload the image before staging'; end if;
  insert into marinecast_private.photos(species,object_name,source_url,photographer,license,reuse_evidence)
    values(lower(btrim(species)),object_name,source_url,photographer,license,reuse_evidence) returning id into photo;
  insert into marinecast_private.audit(actor,action,target) values(auth.uid(),'stage-photo',photo);
  return photo;
end $$;

create function public.beta_photo_publish(photo uuid, action text default 'publish-photo') returns void
language plpgsql security definer set search_path = '' as $$
declare name text;
begin
  if not marinecast_private.owner_mfa() then raise exception 'Owner MFA required' using errcode='42501'; end if;
  if action not in ('publish-photo','revert-photo') then raise exception 'Invalid action'; end if;
  select species into strict name from marinecast_private.photos where id=photo;
  if action='revert-photo' and not exists(select from marinecast_private.audit
      where target=photo and marinecast_private.audit.action='publish-photo')
  then raise exception 'Choose a previously published version'; end if;
  insert into marinecast_private.published_photos(species,photo_id) values(name,photo)
    on conflict(species) do update set photo_id=excluded.photo_id;
  insert into marinecast_private.audit(actor,action,target) values(auth.uid(),action,photo);
end $$;

create function public.beta_photo_catalog(include_drafts boolean default false)
returns table(id uuid,species text,object_name text,source_url text,photographer text,license text, published boolean)
language plpgsql stable security definer set search_path = '' as $$
begin
  if not marinecast_private.active() or (include_drafts and not marinecast_private.owner_mfa())
  then raise exception 'Access denied' using errcode='42501'; end if;
  return query select v.id,v.species,v.object_name,v.source_url,v.photographer,v.license,p.photo_id is not null
    from marinecast_private.photos v left join marinecast_private.published_photos p on v.id=p.photo_id
    where include_drafts or p.photo_id is not null;
end $$;
revoke all on function public.beta_photo_stage(text,text,text,text,text,text), public.beta_photo_publish(uuid,text), public.beta_photo_catalog(boolean) from public;
grant execute on function public.beta_photo_stage(text,text,text,text,text,text), public.beta_photo_publish(uuid,text), public.beta_photo_catalog(boolean) to authenticated;
