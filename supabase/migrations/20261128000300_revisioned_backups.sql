alter table public.fishing_backups add column revision bigint not null default 1 check(revision>0);
revoke insert, update, delete on public.fishing_backups from authenticated;

create function public.beta_save_backup(expected_revision bigint, snapshot jsonb) returns bigint
language plpgsql security definer set search_path = '' as $$
declare
  account uuid := auth.uid();
  updated_revision bigint;
begin
  if not marinecast_private.active() then
    raise exception 'Active account required' using errcode='42501';
  end if;
  if expected_revision = 0 then
    insert into public.fishing_backups(user_id, backup) values(account,snapshot)
      on conflict(user_id) do nothing returning revision into updated_revision;
  else
    update public.fishing_backups set backup=snapshot, revision=revision+1
      where user_id=account and revision=expected_revision returning revision into updated_revision;
  end if;
  return updated_revision;
end $$;
revoke all on function public.beta_save_backup(bigint,jsonb) from public;
grant execute on function public.beta_save_backup(bigint,jsonb) to authenticated;
