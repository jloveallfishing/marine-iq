begin;
insert into auth.users (id,email,confirmed_at) values
('00000000-0000-4000-8000-000000000091','owner@example.invalid',now()),
('00000000-0000-4000-8000-000000000092','active@example.invalid',now());
update marinecast_private.accounts set is_owner=true where user_id='00000000-0000-4000-8000-000000000091';

set local role authenticated;
set local request.jwt.claims='{"sub":"00000000-0000-4000-8000-000000000092","aal":"aal2"}';
do $$ begin
  begin perform public.beta_owner_invitations(); raise exception 'Customer can list invitations';
  exception when insufficient_privilege then null; end;
end $$;
set local request.jwt.claims='{"sub":"00000000-0000-4000-8000-000000000091","aal":"aal1"}';
do $$ begin
  begin perform public.beta_owner_invitations(); raise exception 'Owner bypassed MFA';
  exception when insufficient_privilege then null; end;
  begin perform public.beta_invitation_reserve('00000000-0000-4000-8000-000000000091','test@example.invalid',false,'free',null);
    raise exception 'Browser can reserve directly';
  exception when insufficient_privilege then null; end;
end $$;
reset role;

do $$
declare
  owner constant uuid := '00000000-0000-4000-8000-000000000091';
  tester constant uuid := '00000000-0000-4000-8000-000000000093';
  expires constant timestamptz := now()+interval '30 days';
  reserved jsonb;
  old_attempt uuid;
begin
  if public.beta_invitation_reserve(owner,'active@example.invalid',false,'free',null)->>'code'<>'existing_account'
  then raise exception 'Active account was invited'; end if;
  reserved := public.beta_invitation_reserve(owner,' TEST@example.invalid ',false,'dated',expires);
  if reserved->>'code'<>'reserved' then raise exception 'Reservation failed'; end if;
  old_attempt := (reserved->>'attempt')::uuid;
  if public.beta_invitation_reserve(owner,'test@example.invalid',false,'free',null)->>'code'<>'invitation_exists'
  then raise exception 'Duplicated an invitation'; end if;
  if public.beta_invitation_reserve(owner,'test@example.invalid',true,null,null)->>'code'<>'rate_limited'
  then raise exception 'Resend ignored cooldown'; end if;
  insert into auth.users(id,email,invited_at) values(tester,'test@example.invalid',clock_timestamp());
  if public.beta_invitation_finish('test@example.invalid',old_attempt,'unknown',3600)<>'submitted'
  then raise exception 'Committed Auth invite not reconciled'; end if;
  if (select expires_at from marinecast_private.entitlements where user_id=tester) is distinct from expires
  then raise exception 'Dated entitlement missing'; end if;
  update marinecast_private.invitations set requested_at=now()-interval '3 minutes',
    token_expires_at=now()-interval '1 second' where email='test@example.invalid';
  update auth.users set invited_at=now()-interval '3 minutes' where id=tester;
  perform set_config('request.jwt.claims',jsonb_build_object('sub',owner,'aal','aal2')::text,true);
  if (select state from public.beta_owner_invitations()) is distinct from 'Expired' then raise exception 'Expiry missing'; end if;
  delete from marinecast_private.entitlements where user_id=tester;
  reserved := public.beta_invitation_reserve(owner,'test@example.invalid',true,null,null);
  if reserved->>'code'<>'reserved' then raise exception 'Resend rejected'; end if;
  if public.beta_invitation_finish('test@example.invalid',old_attempt,'failed',3600)<>'unknown'
  then raise exception 'Obsolete attempt changed current state'; end if;
  update auth.users set invited_at=clock_timestamp() where id=tester;
  if public.beta_invitation_finish('test@example.invalid',(reserved->>'attempt')::uuid,'submitted',3600)<>'submitted'
  then raise exception 'Resend not recorded'; end if;
  if exists(select from marinecast_private.entitlements where user_id=tester)
  then raise exception 'Resend restored revoked membership'; end if;
  update auth.users set confirmed_at=now() where id=tester;
  if (select state from public.beta_owner_invitations()) is distinct from 'Accepted' then raise exception 'Acceptance missing'; end if;
  if public.beta_invitation_reserve(owner,'test@example.invalid',true,null,null)->>'code'<>'existing_account'
  then raise exception 'Confirmed user could be reinvited'; end if;
  reserved := public.beta_invitation_reserve(owner,'error@example.invalid',false,'free',null);
  if public.beta_invitation_finish('error@example.invalid',(reserved->>'attempt')::uuid,'failed',3600)<>'failed'
  then raise exception 'Provider failure not recorded'; end if;
  reserved := public.beta_invitation_reserve(owner,'life@example.invalid',false,'lifetime',null);
  insert into auth.users(id,email,invited_at)
    values('00000000-0000-4000-8000-000000000094','life@example.invalid',clock_timestamp());
  if public.beta_invitation_finish('life@example.invalid',(reserved->>'attempt')::uuid,'submitted',3600)<>'submitted'
  then raise exception 'Lifetime invite not recorded'; end if;
  if not exists(select from marinecast_private.entitlements where user_id='00000000-0000-4000-8000-000000000094' and expires_at is null)
  then raise exception 'Lifetime entitlement missing'; end if;
  reserved := public.beta_invitation_reserve(owner,'free@example.invalid',false,'free',null);
  insert into auth.users(id,email,invited_at)
    values('00000000-0000-4000-8000-000000000095','free@example.invalid',clock_timestamp());
  if public.beta_invitation_finish('free@example.invalid',(reserved->>'attempt')::uuid,'submitted',3600)<>'submitted'
  then raise exception 'Free invite not recorded'; end if;
  if exists(select from marinecast_private.entitlements where user_id='00000000-0000-4000-8000-000000000095')
  then raise exception 'Free invitation changed entitlements'; end if;
  for n in 1..5 loop
    perform public.beta_invitation_reserve(owner,'test'||n||'@example.invalid',false,'lifetime',null);
  end loop;
  if public.beta_invitation_reserve(owner,'quota@example.invalid',false,'free',null)->>'code'<>'rate_limited'
  then raise exception 'Owner quota not enforced'; end if;
end $$;
rollback;
