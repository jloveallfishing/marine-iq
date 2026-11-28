begin;
insert into auth.users(id) values ('00000000-0000-4000-8000-000000000001');
set local role authenticated;
set local request.jwt.claims='{"sub":"00000000-0000-4000-8000-000000000001","aal":"aal1"}';
do $$
declare original jsonb := '{"format":"marinecast-backup","version":2,"activeTrip":{"retained":2}}';
begin
  if public.beta_save_backup(0, original) is distinct from 1::bigint then raise exception 'Initial revision'; end if;
  if public.beta_save_backup(0, original) is not null then raise exception 'Stale create was accepted'; end if;
  if public.beta_save_backup(1, original) is distinct from 2::bigint then raise exception 'Revision did not advance'; end if;
  if public.beta_save_backup(1, '{"format":"marinecast-backup","version":2}') is not null
  then raise exception 'Stale client overwrote backup'; end if;
  if (select backup from public.fishing_backups) is distinct from original then raise exception 'Backup changed'; end if;
  begin
    update public.fishing_backups set backup=original;
    raise exception 'Direct write bypassed the revision check';
  exception when insufficient_privilege then null;
  end;
end $$;
reset role;
update marinecast_private.accounts set suspended=true;
set local role authenticated;
do $$ begin
  if exists(select from public.fishing_backups) then raise exception 'Suspended reader'; end if;
  begin
    perform public.beta_save_backup(2,'{"format":"marinecast-backup","version":2}');
    raise exception 'Suspended write';
  exception when insufficient_privilege then null;
  end;
end $$;
rollback;
