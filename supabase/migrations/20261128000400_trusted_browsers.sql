-- Private rows survive token revocation so old JWTs stay denied until they expire.
create table marinecast_private.trusted_browsers (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references marinecast_private.accounts on delete cascade,
  auth_session uuid not null unique,
  cookie_hash text not null unique,
  sealed_session text not null,
  label text not null check (length(label) between 1 and 80),
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  revoked_at timestamptz
);
alter table marinecast_private.trusted_browsers enable row level security;

create or replace function marinecast_private.active() returns boolean
language sql stable security definer set search_path = ''
as $$
 select exists(select from marinecast_private.accounts where user_id=auth.uid() and not suspended)
   and not exists (select from marinecast_private.trusted_browsers t
     where t.auth_session::text=auth.jwt()->>'session_id' and (t.revoked_at is not null or t.expires_at<=now()));
$$;

create function public.beta_browser_store(operation text, cookie text, payload jsonb default '{}') returns jsonb
language plpgsql security definer set search_path = ''
as $$
declare saved marinecast_private.trusted_browsers;
begin
  if operation='create' then
    insert into marinecast_private.trusted_browsers(user_id,auth_session,cookie_hash,sealed_session,label,expires_at)
      select a.user_id,(payload->>'authSession')::uuid,cookie,payload->>'sealed',payload->>'label',now()+interval '30 days'
      from marinecast_private.accounts a where a.user_id=(payload->>'userId')::uuid and not a.is_owner and not a.suspended
      returning * into saved;
  elsif operation='refresh' then
    update marinecast_private.trusted_browsers set sealed_session=payload->>'sealed'
    where cookie_hash=cookie and sealed_session=payload->>'previous' and revoked_at is null and expires_at>now()
      and exists(select from marinecast_private.accounts a where a.user_id=trusted_browsers.user_id and not a.suspended and not a.is_owner)
    returning * into saved;
  elsif operation='read' then
    select t.* into saved from marinecast_private.trusted_browsers t join marinecast_private.accounts a using(user_id)
      where t.cookie_hash=cookie and t.revoked_at is null and t.expires_at>now() and not a.suspended and not a.is_owner;
  elsif operation='revoke' then
    update marinecast_private.trusted_browsers set revoked_at=now(), sealed_session=''
      where cookie_hash=cookie and revoked_at is null returning * into saved;
  else raise exception 'Unsupported browser operation';
  end if;
  if saved.id is null then return null; end if;
  return jsonb_build_object('id',saved.id,'sealed',saved.sealed_session,'userId',saved.user_id,
    'authSession',saved.auth_session,'expiresAt',saved.expires_at);
end $$;
revoke all on function public.beta_browser_store(text,text,jsonb) from public, anon, authenticated;
grant execute on function public.beta_browser_store(text,text,jsonb) to service_role;

create function public.beta_trusted_browsers() returns table(id uuid,label text,created_at timestamptz,expires_at timestamptz)
language sql stable security definer set search_path = ''
as $$
  select t.id,t.label,t.created_at,t.expires_at from marinecast_private.trusted_browsers t
    where t.user_id=auth.uid() and t.revoked_at is null and t.expires_at>now() and marinecast_private.active()
    order by t.created_at desc;
$$;

create function public.beta_revoke_browser(browser uuid) returns boolean
language plpgsql security definer set search_path = ''
as $$
begin
  update marinecast_private.trusted_browsers set revoked_at=now(), sealed_session=''
    where id=browser and user_id=auth.uid() and revoked_at is null and marinecast_private.active();
  return found;
end $$;
revoke all on function public.beta_trusted_browsers(), public.beta_revoke_browser(uuid) from public, anon;
grant execute on function public.beta_trusted_browsers(), public.beta_revoke_browser(uuid) to authenticated;

create function public.beta_revoke_all_browsers() returns void
language plpgsql security definer set search_path = ''
as $$
begin
  if not marinecast_private.active() then raise exception 'Active account required' using errcode='42501'; end if;
  update marinecast_private.trusted_browsers set revoked_at=now(), sealed_session=''
    where user_id=auth.uid() and revoked_at is null;
end $$;
revoke all on function public.beta_revoke_all_browsers() from public, anon;
grant execute on function public.beta_revoke_all_browsers() to authenticated;
