begin;
insert into auth.users(id) values
('00000000-0000-4000-8000-000000000001'),
('00000000-0000-4000-8000-000000000002'),
('00000000-0000-4000-8000-000000000003');
update marinecast_private.accounts set is_owner=true where user_id='00000000-0000-4000-8000-000000000001';

set local role authenticated;
set local request.jwt.claims='{"sub":"00000000-0000-4000-8000-000000000002","aal":"aal2"}';
insert into public.fishing_backups(backup) values ('{"format":"marinecast-backup","version":2,"activeTrip":{"retained":2}}');
do $$ begin
  if (select count(*) from public.fishing_backups)<>1 then raise exception 'Account cannot read its backup'; end if;
  begin perform public.beta_owner_audit(); raise exception 'AAL2 member granted admin'; exception when insufficient_privilege then null; end;
end $$;

set local request.jwt.claims='{"sub":"00000000-0000-4000-8000-000000000003","aal":"aal1"}';
do $$ begin
  if exists(select from public.fishing_backups) then raise exception 'Cross-account read'; end if;
  update public.fishing_backups set backup='{"format":"marinecast-backup","version":2}';
  if found then raise exception 'Cross-account update'; end if;
  begin
    insert into public.fishing_backups values ('00000000-0000-4000-8000-000000000002','{"format":"marinecast-backup","version":2}');
    raise exception 'Cross-account write';
  exception when insufficient_privilege then null; end;
  begin
    insert into storage.objects(bucket_id,name) values ('fish-photos','unauthorized.jpg');
    raise exception 'Member upload was accepted';
  exception when insufficient_privilege then null; end;
end $$;

set local request.jwt.claims='{"sub":"00000000-0000-4000-8000-000000000001","aal":"aal1"}';
do $$ begin
  begin perform public.beta_owner_accounts(); raise exception 'Owner skipped MFA'; exception when insufficient_privilege then null; end;
end $$;
set local request.jwt.claims='{"sub":"00000000-0000-4000-8000-000000000001","aal":"aal2"}';
select public.beta_owner_change('grant-pro','00000000-0000-4000-8000-000000000002',null);
select public.beta_owner_change('grant-pro','00000000-0000-4000-8000-000000000003',now()+interval '1 day');
select * from public.beta_owner_accounts();
do $$
declare first_photo uuid; second_photo uuid;
begin
  if exists(select from public.fishing_backups) then raise exception 'Owner can see member backups'; end if;
  insert into storage.objects(bucket_id,name) values ('fish-photos','v1.jpg'),('fish-photos','v2.jpg');
  first_photo := public.beta_photo_stage('Blue rockfish','v1.jpg','https://example.invalid/source','Sample','CC0','Synthetic evidence');
  second_photo := public.beta_photo_stage('Blue rockfish','v2.jpg','https://example.invalid/source','Sample','CC0','Synthetic evidence');
  perform public.beta_photo_publish(first_photo);
  perform public.beta_photo_publish(second_photo);
  perform public.beta_photo_publish(first_photo,'revert-photo');
  if (select count(*) from public.beta_owner_audit())<>7 then raise exception 'Audit trail incomplete'; end if;
end $$;

set local request.jwt.claims='{"sub":"00000000-0000-4000-8000-000000000002","aal":"aal1"}';
do $$ begin
  if not (public.beta_membership()->>'pro')::boolean then raise exception 'Pro grant unavailable'; end if;
  if (select array_agg(name) from storage.objects)<>array['v1.jpg'] then raise exception 'Draft photo leaked or revert failed'; end if;
  if (select count(*) from public.beta_photo_catalog())<>1 then raise exception 'Public catalog mismatch'; end if;
end $$;
set local request.jwt.claims='{"sub":"00000000-0000-4000-8000-000000000001","aal":"aal2"}';
select public.beta_owner_change('suspend','00000000-0000-4000-8000-000000000002');
set local request.jwt.claims='{"sub":"00000000-0000-4000-8000-000000000002","aal":"aal1"}';
do $$ begin
  if exists(select from public.fishing_backups) or exists(select from storage.objects)
  then raise exception 'Suspended account has access'; end if;
end $$;
set local request.jwt.claims='{"sub":"00000000-0000-4000-8000-000000000001","aal":"aal2"}';
select public.beta_owner_change('reinstate','00000000-0000-4000-8000-000000000002');
set local request.jwt.claims='{"sub":"00000000-0000-4000-8000-000000000002","aal":"aal1"}';
do $$ begin
  if (select backup->'activeTrip'->>'retained' from public.fishing_backups) is distinct from '2'
  then raise exception 'Suspension altered backup'; end if;
end $$;
rollback;
