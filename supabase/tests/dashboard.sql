begin;
insert into auth.users (id,email,invited_at,confirmed_at) values
('00000000-0000-4000-8000-000000000001','owner@example.invalid',now(),now()),
('00000000-0000-4000-8000-000000000002','tester@example.invalid',now(),now()),
('00000000-0000-4000-8000-000000000003','pending@example.invalid',now(),null);
update marinecast_private.accounts set is_owner=true where user_id='00000000-0000-4000-8000-000000000001';
set local role authenticated;
set local request.jwt.claims='{"sub":"00000000-0000-4000-8000-000000000002","aal":"aal2"}';
select public.beta_submit_feedback('Bug','Synthetic report');
do $$ begin
  begin perform public.beta_owner_summary(); raise exception 'Member obtained summary'; exception when insufficient_privilege then null; end;
  begin perform public.beta_owner_directory(); raise exception 'Member obtained directory'; exception when insufficient_privilege then null; end;
  begin perform public.beta_owner_feedback(); raise exception 'Member read beta feedback'; exception when insufficient_privilege then null; end;
end $$;
set local request.jwt.claims='{"sub":"00000000-0000-4000-8000-000000000001","aal":"aal1"}';
do $$ begin
  if not (public.beta_membership()->>'owner')::boolean then raise exception 'Owner cannot start MFA'; end if;
  begin perform public.beta_owner_directory(); raise exception 'Owner bypassed MFA'; exception when insufficient_privilege then null; end;
end $$;
set local request.jwt.claims='{"sub":"00000000-0000-4000-8000-000000000001","aal":"aal2"}';
select public.beta_owner_change('grant-pro','00000000-0000-4000-8000-000000000002',null);
do $$ begin
  if public.beta_owner_summary() <> '{"accounts":1,"testers":1,"pending":1,"pro":1}'::jsonb
  then raise exception 'Incorrect summary'; end if;
  if (select email from public.beta_owner_directory() where state='Pending') is distinct from 'pending@example.invalid'
  then raise exception 'Missing pending invite'; end if;
  if (select description from public.beta_owner_feedback()) is distinct from 'Synthetic report'
  then raise exception 'Missing feedback'; end if;
end $$;
select public.beta_owner_change('suspend','00000000-0000-4000-8000-000000000002');
set local request.jwt.claims='{"sub":"00000000-0000-4000-8000-000000000002","aal":"aal1"}';
do $$ begin
  begin perform public.beta_submit_feedback('Bug','Denied'); raise exception 'Suspended user could submit'; exception when insufficient_privilege then null; end;
end $$;
rollback;
