-- One reservation per normalized address. Auth remains the issuer of one-time links.
create table marinecast_private.invitations (
  email text primary key,
  actor uuid not null,
  membership text not null check (membership in ('free','lifetime','dated')),
  membership_expires_at timestamptz,
  attempt uuid not null,
  requested_at timestamptz not null,
  result text not null check (result in ('sending','submitted','failed','unknown')),
  user_id uuid,
  token_expires_at timestamptz
);
alter table marinecast_private.invitations enable row level security;
revoke all on marinecast_private.invitations from public, anon, authenticated;

create function public.beta_invitation_reserve(p_actor uuid, p_email text, p_resend boolean,
  p_membership text, p_expiration timestamptz) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  saved marinecast_private.invitations;
  account record;
  stamp timestamptz := clock_timestamp();
begin
  if not exists(select from marinecast_private.accounts where user_id=p_actor and is_owner and not suspended)
  then raise exception 'Owner required' using errcode='42501'; end if;
  p_email := lower(btrim(p_email));
  if p_email is null or length(p_email)>254 or p_email !~ '^[^[:space:]@]+@[^[:space:]@]+\.[^[:space:]@]+$'
    then return jsonb_build_object('code','invalid_email'); end if;
  -- Always acquire locks in this order to serialize both actor quotas and recipient reservations.
  perform pg_advisory_xact_lock(hashtextextended('invite-owner:'||p_actor::text,0));
  perform pg_advisory_xact_lock(hashtextextended('invite-email:'||p_email,0));
  select * into saved from marinecast_private.invitations where email=p_email;
  select u.id,u.invited_at,u.confirmed_at,a.suspended,a.is_owner into account
    from auth.users u join marinecast_private.accounts a on a.user_id=u.id
    where lower(u.email)=p_email order by u.confirmed_at desc nulls last limit 1;
  if account.confirmed_at is not null or account.is_owner or account.suspended or
     (account.id is not null and account.invited_at is null)
  then return jsonb_build_object('code','existing_account'); end if;
  if not p_resend and (saved.email is not null or account.id is not null)
  then return jsonb_build_object('code','invitation_exists'); end if;
  if p_resend and saved.email is null and account.id is null
  then return jsonb_build_object('code','invitation_missing'); end if;
  if saved.requested_at>stamp-interval '2 minutes' or account.invited_at>stamp-interval '2 minutes'
     or (select count(*) from marinecast_private.audit where actor=p_actor
       and action='invitation-reserved' and created_at>stamp-interval '1 hour')>=10
  then return jsonb_build_object('code','rate_limited'); end if;
  if p_resend then
    p_membership := coalesce(saved.membership,'free');
    p_expiration := saved.membership_expires_at;
    if p_membership='dated' and p_expiration<=stamp
    then p_membership:='free'; p_expiration:=null; end if;
  end if;
  if p_membership is null or p_membership not in ('free','lifetime','dated')
    or (p_membership='dated' and (p_expiration is null or p_expiration<=stamp))
    or (p_membership<>'dated' and p_expiration is not null)
  then return jsonb_build_object('code','invalid_membership'); end if;
  insert into marinecast_private.invitations (email,actor,membership,membership_expires_at,attempt,requested_at,result,user_id)
  values (p_email,p_actor,p_membership,p_expiration,gen_random_uuid(),stamp,'sending',account.id)
  on conflict (email) do update set actor=excluded.actor,membership=excluded.membership,
    membership_expires_at=excluded.membership_expires_at,attempt=excluded.attempt,
    requested_at=excluded.requested_at,result=excluded.result,user_id=excluded.user_id
  returning * into saved;
  insert into marinecast_private.audit(actor,action,target) values(p_actor,'invitation-reserved',account.id);
  return jsonb_build_object('code','reserved','attempt',saved.attempt);
end $$;

create function public.beta_invitation_finish(p_email text, p_attempt uuid, p_result text, p_ttl integer)
returns text language plpgsql security definer set search_path = '' as $$
declare
  saved marinecast_private.invitations;
  account record;
  outcome text;
begin
  if p_result is null or p_result not in ('submitted','failed','unknown') or p_ttl is null or p_ttl not between 60 and 86400
  then raise exception 'Invalid invitation outcome'; end if;
  select * into saved from marinecast_private.invitations
    where email=p_email and attempt=p_attempt and result='sending' for update;
  if not found then return 'unknown'; end if;
  select u.id,u.invited_at,a.suspended,a.is_owner into account
    from auth.users u join marinecast_private.accounts a on a.user_id=u.id
    where lower(u.email)=p_email and u.invited_at>=saved.requested_at and
      (saved.user_id is null or saved.user_id=u.id)
    order by u.invited_at desc limit 1;
  outcome := case when account.id is not null then 'submitted'
    when p_result='failed' then 'failed' else 'unknown' end;
  if outcome='submitted' and not account.is_owner and not account.suspended and saved.membership<>'free'
    and (saved.membership_expires_at is null or saved.membership_expires_at>clock_timestamp())
  then
    -- A resend must not change a separately edited or revoked grant.
    if saved.token_expires_at is null then
      insert into marinecast_private.entitlements(user_id,expires_at) values(account.id,saved.membership_expires_at)
        on conflict (user_id) do nothing;
    end if;
  end if;
  update marinecast_private.invitations set result=outcome,user_id=coalesce(account.id,saved.user_id),
    token_expires_at=coalesce(account.invited_at+make_interval(secs=>p_ttl),saved.token_expires_at)
    where email=p_email;
  insert into marinecast_private.audit(actor,action,target)
    values(saved.actor,'invitation-'||outcome,coalesce(account.id,saved.user_id));
  return outcome;
end $$;

create function public.beta_owner_invitations()
returns table(email text, state text, membership text, membership_expires_at timestamptz,
  token_expires_at timestamptz,last_attempt_at timestamptz)
language plpgsql stable security definer set search_path = '' as $$
begin
  if not marinecast_private.owner_mfa() then raise exception 'Owner MFA required' using errcode='42501'; end if;
  return query select listed.* from (
  select i.email,
    case when a.suspended or a.is_owner then 'Unavailable'
      when u.confirmed_at is not null then 'Accepted'
      when i.result='sending' and i.requested_at>now()-interval '2 minutes' then 'Sending'
      when i.result='sending' or i.result='unknown' then 'Unconfirmed'
      when i.result='failed' then 'Failed'
      when i.token_expires_at<=now() then 'Expired' else 'Pending' end,
    i.membership,i.membership_expires_at,i.token_expires_at,i.requested_at
    from marinecast_private.invitations i
    left join auth.users u on u.id=i.user_id
    left join marinecast_private.accounts a on a.user_id=u.id
  union all
  select u.email::text,'Unconfirmed',
    case when e.user_id is null then 'free' when e.expires_at is null then 'lifetime' else 'dated' end,
    e.expires_at,null::timestamptz,u.invited_at
    from auth.users u join marinecast_private.accounts a on u.id=a.user_id
    left join marinecast_private.entitlements e on e.user_id=u.id
    where u.invited_at is not null and u.confirmed_at is null and not a.is_owner and not a.suspended
      and not exists (select from marinecast_private.invitations i where i.email=lower(u.email))
  ) listed order by listed.requested_at desc limit 200;
end $$;

revoke all on function public.beta_invitation_reserve(uuid,text,boolean,text,timestamptz),
  public.beta_invitation_finish(text,uuid,text,integer),public.beta_owner_invitations()
  from public, anon, authenticated;
grant execute on function public.beta_invitation_reserve(uuid,text,boolean,text,timestamptz),
  public.beta_invitation_finish(text,uuid,text,integer) to service_role;
grant execute on function public.beta_owner_invitations() to authenticated;
