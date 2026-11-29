-- All principals and payloads are synthetic. Each JWT context is independent.
begin;
insert into auth.users(id,email,confirmed_at) values
('30000000-0000-4000-8000-000000000001','owner-isolation@example.invalid',now()),
('30000000-0000-4000-8000-000000000002','customer-a@example.invalid',now()),
('30000000-0000-4000-8000-000000000003','customer-b@example.invalid',now());
update marinecast_private.accounts set is_owner=true
where user_id='30000000-0000-4000-8000-000000000001';

set local role authenticated;
set local request.jwt.claims='{"sub":"30000000-0000-4000-8000-000000000002","aal":"aal1"}';
select public.beta_save_backup(0,'{"format":"marinecast-backup","version":2,"entries":[{"id":"synthetic-a"}]}');
set local request.jwt.claims='{"sub":"30000000-0000-4000-8000-000000000003","aal":"aal2"}';
select public.beta_save_backup(0,'{"format":"marinecast-backup","version":2,"entries":[{"id":"synthetic-b"}]}');
do $$
begin
  if (select count(*) from public.fishing_backups)<>1
    or (select backup#>>'{entries,0,id}' from public.fishing_backups) is distinct from 'synthetic-b'
  then raise exception 'Customer B storage isolation failed'; end if;
  begin perform public.beta_owner_directory(); raise exception 'Non-owner has owner access';
  exception when insufficient_privilege then null; end;
end $$;

set local request.jwt.claims='{"sub":"30000000-0000-4000-8000-000000000001","aal":"aal1"}';
do $$ begin
  begin perform public.beta_owner_summary(); raise exception 'Owner MFA bypass';
  exception when insufficient_privilege then null; end;
end $$;
set local request.jwt.claims='{"sub":"30000000-0000-4000-8000-000000000001","aal":"aal2"}';
select public.beta_owner_summary();
do $$ begin
  if exists(select from public.fishing_backups) then raise exception 'Owner can see private customer backups'; end if;
end $$;
select public.beta_owner_change('grant-pro','30000000-0000-4000-8000-000000000002',null);
select public.beta_owner_change('revoke-pro','30000000-0000-4000-8000-000000000002');

set local request.jwt.claims='{"sub":"30000000-0000-4000-8000-000000000002","aal":"aal1"}';
do $$ begin
  if (select count(*) from public.fishing_backups)<>1
    or (select backup#>>'{entries,0,id}' from public.fishing_backups) is distinct from 'synthetic-a'
  then raise exception 'Customer A backup changed after Pro revocation'; end if;
  if (public.beta_membership()->>'pro')::boolean then raise exception 'Pro revocation failed'; end if;
end $$;

set local request.jwt.claims='{"sub":"30000000-0000-4000-8000-000000000001","aal":"aal2"}';
select public.beta_owner_change('suspend','30000000-0000-4000-8000-000000000002');
set local request.jwt.claims='{"sub":"30000000-0000-4000-8000-000000000002","aal":"aal1"}';
do $$ begin
  if exists(select from public.fishing_backups) then raise exception 'Suspended customer can read'; end if;
  begin perform public.beta_save_backup(1,'{"format":"marinecast-backup","version":2}');
    raise exception 'Suspended customer can write';
  exception when insufficient_privilege then null; end;
end $$;
set local request.jwt.claims='{"sub":"30000000-0000-4000-8000-000000000003","aal":"aal2"}';
do $$ begin
  if (select backup#>>'{entries,0,id}' from public.fishing_backups) is distinct from 'synthetic-b'
  then raise exception 'Customer A suspension affected customer B'; end if;
end $$;
rollback;
