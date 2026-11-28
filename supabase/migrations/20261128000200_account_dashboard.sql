create or replace function public.beta_membership() returns jsonb
language sql stable security definer set search_path = '' as $$
  select jsonb_build_object('active', marinecast_private.active(),
    'pro', marinecast_private.active() and exists(select from marinecast_private.entitlements
      where user_id = auth.uid() and (expires_at is null or expires_at > now())),
    'expiresAt', (select expires_at from marinecast_private.entitlements where user_id = auth.uid()),
    'owner', exists(select from marinecast_private.accounts where user_id = auth.uid() and is_owner and not suspended),
    'ownerMfa', marinecast_private.owner_mfa())
$$;

create function public.beta_owner_summary() returns jsonb
language plpgsql stable security definer set search_path = '' as $$
begin
  if not marinecast_private.owner_mfa() then raise exception 'Owner MFA required' using errcode='42501'; end if;
  return (select jsonb_build_object(
    'accounts', count(*) filter (where not a.is_owner and u.confirmed_at is not null),
    'testers', count(*) filter (where not a.is_owner and not a.suspended and u.confirmed_at is not null),
    'pending', count(*) filter (where u.invited_at is not null and u.confirmed_at is null),
    'pro', count(*) filter (where not a.is_owner and not a.suspended and u.confirmed_at is not null
      and e.user_id is not null and (e.expires_at is null or e.expires_at > now())))
    from marinecast_private.accounts a join auth.users u on u.id=a.user_id
    left join marinecast_private.entitlements e on e.user_id=a.user_id);
end $$;

create function public.beta_owner_directory()
returns table(user_id uuid, email text, state text, pro_granted boolean, expires_at timestamptz)
language plpgsql stable security definer set search_path = '' as $$
begin
  if not marinecast_private.owner_mfa() then raise exception 'Owner MFA required' using errcode='42501'; end if;
  return query select a.user_id,u.email::text,
    case when a.suspended then 'Suspended' when u.confirmed_at is null then 'Pending' else 'Active' end,
    e.user_id is not null,e.expires_at
    from marinecast_private.accounts a join auth.users u on u.id=a.user_id
    left join marinecast_private.entitlements e on e.user_id=a.user_id
    where not a.is_owner order by u.email;
end $$;

create table marinecast_private.feedback (
  id uuid primary key default gen_random_uuid(),
  user_id uuid references marinecast_private.accounts on delete set null,
  category text not null check(category in ('Bug','Suggestion','Incorrect data')),
  description text not null check(char_length(btrim(description)) between 1 and 1600),
  created_at timestamptz not null default now()
);

create function public.beta_submit_feedback(category text, description text) returns void
language plpgsql security definer set search_path = '' as $$
begin
  if not marinecast_private.active() then raise exception 'Active account required' using errcode='42501'; end if;
  perform pg_advisory_xact_lock(hashtextextended(auth.uid()::text,0));
  if (select count(*) from marinecast_private.feedback
    where user_id=auth.uid() and created_at>now()-interval '1 hour')>=5
  then raise exception 'Try again later'; end if;
  insert into marinecast_private.feedback(user_id,category,description) values(auth.uid(),category,description);
end $$;

create function public.beta_owner_feedback()
returns table(category text, description text, created_at timestamptz)
language plpgsql stable security definer set search_path = '' as $$
begin
  if not marinecast_private.owner_mfa() then raise exception 'Owner MFA required' using errcode='42501'; end if;
  return query select f.category,f.description,f.created_at
    from marinecast_private.feedback f order by f.created_at desc limit 200;
end $$;

revoke all on function public.beta_owner_summary(),public.beta_owner_directory(),
  public.beta_submit_feedback(text,text),public.beta_owner_feedback() from public;
grant execute on function public.beta_owner_summary(),public.beta_owner_directory(),
  public.beta_submit_feedback(text,text),public.beta_owner_feedback() to authenticated;
