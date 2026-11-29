set local role authenticated;
set local request.jwt.claims='{"sub":"00000000-0000-4000-8000-000000000092","aal":"aal1","session_id":"00000000-0000-4000-8000-000000000099"}';
do $$ begin
  if (public.beta_membership()->>'pro')::boolean is distinct from true then
    raise exception 'Legacy membership unavailable after upgrade';
  end if;
  if (select revision from public.fishing_backups) is distinct from 7::bigint
    or (select backup from public.fishing_backups) is distinct from
       '{"format":"marinecast-backup","version":2,"activeTrip":{"retained":2,"released":1}}'::jsonb then
    raise exception 'Legacy backup changed or became inaccessible';
  end if;
end $$;

set local request.jwt.claims='{"sub":"00000000-0000-4000-8000-000000000091","aal":"aal1"}';
do $$ begin
  if exists(select from public.fishing_backups) then raise exception 'Owner could read an angler backup'; end if;
  begin perform public.beta_owner_directory(); raise exception 'Owner bypassed MFA';
  exception when insufficient_privilege then null;
  end;
end $$;
set local request.jwt.claims='{"sub":"00000000-0000-4000-8000-000000000091","aal":"aal2"}';
select public.beta_owner_directory();
reset role;
delete from auth.users where id in ('00000000-0000-4000-8000-000000000091','00000000-0000-4000-8000-000000000092');
commit;
