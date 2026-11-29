begin;
insert into auth.users(id,email,confirmed_at) values
('40000000-0000-4000-8000-000000000001','trust-a@example.invalid',now()),
('40000000-0000-4000-8000-000000000002','trust-b@example.invalid',now());

set local role service_role;
select public.beta_browser_store('create','synthetic-hash',
'{"userId":"40000000-0000-4000-8000-000000000001","authSession":"50000000-0000-4000-8000-000000000001","sealed":"encrypted-test","label":"Test phone"}');
select public.beta_browser_store('create','other-hash',
'{"userId":"40000000-0000-4000-8000-000000000002","authSession":"50000000-0000-4000-8000-000000000002","sealed":"encrypted-test","label":"Other phone"}');

set local role authenticated;
set local request.jwt.claims='{"sub":"40000000-0000-4000-8000-000000000001","session_id":"50000000-0000-4000-8000-000000000001","aal":"aal1"}';
do $$ begin
  if (select count(*) from public.beta_trusted_browsers())<>1 then raise exception 'Device isolation failed'; end if;
  if not (public.beta_membership()->>'active')::boolean then raise exception 'Trusted browser was refused'; end if;
  begin perform public.beta_browser_store('read','synthetic-hash');
    raise exception 'Client accessed server credential state';
  exception when insufficient_privilege then null; end;
end $$;

select public.beta_save_backup(0,'{"format":"marinecast-backup","version":2,"entries":[{"id":"before-revoke"}]}');
select public.beta_revoke_browser(id) from public.beta_trusted_browsers();
do $$ begin
  if (public.beta_membership()->>'active')::boolean or exists(select from public.fishing_backups)
  then raise exception 'Revoked JWT still grants access'; end if;
  begin perform public.beta_save_backup(1,'{"format":"marinecast-backup","version":2}');
    raise exception 'Revoked JWT wrote a backup';
  exception when insufficient_privilege then null; end;
end $$;

set local request.jwt.claims='{"sub":"40000000-0000-4000-8000-000000000001","session_id":"50000000-0000-4000-8000-000000000099","aal":"aal1"}';
do $$ begin
  if (select backup#>>'{entries,0,id}' from public.fishing_backups) is distinct from 'before-revoke'
  then raise exception 'Revoking a browser changed records'; end if;
end $$;

set local request.jwt.claims='{"sub":"40000000-0000-4000-8000-000000000002","session_id":"50000000-0000-4000-8000-000000000002","aal":"aal1"}';
do $$ begin
  if (select count(*) from public.beta_trusted_browsers())<>1 then raise exception 'Other account was affected'; end if;
end $$;
select public.beta_revoke_all_browsers();
do $$ begin
  if (public.beta_membership()->>'active')::boolean then raise exception 'Recovery did not revoke other tokens'; end if;
end $$;
rollback;
