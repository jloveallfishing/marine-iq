-- Install only after isolated review. Existing accounts stay on legacy sync until explicit cutover.
create table marinecast_private.encrypted_backups (
  user_id uuid primary key references marinecast_private.accounts on delete cascade,
  revision bigint not null check (revision between 1 and 9007199254740991),
  envelope jsonb not null,
  recovery jsonb not null
);
alter table marinecast_private.encrypted_backups enable row level security;
revoke all on marinecast_private.encrypted_backups from public, anon, authenticated;

-- All customer writes use this same per-account transaction lock.
create or replace function public.beta_save_backup(expected_revision bigint, snapshot jsonb) returns bigint
language plpgsql security definer set search_path = '' as $$
declare
  account uuid := auth.uid();
  updated_revision bigint;
begin
  if not marinecast_private.active() then
    raise exception 'Active account required' using errcode='42501';
  end if;
  perform pg_advisory_xact_lock(hashtextextended(account::text, 0));
  if exists(select from marinecast_private.encrypted_backups where user_id=account) then
    raise exception 'Upgrade required for encrypted backups' using errcode='55000';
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

create function public.beta_read_encrypted_backup() returns jsonb
language plpgsql security definer set search_path = '' as $$
begin
  if not marinecast_private.active() then
    raise exception 'Active account required' using errcode='42501';
  end if;
  return (select jsonb_build_object('revision',revision,'envelope',envelope,'recovery',recovery)
    from marinecast_private.encrypted_backups where user_id=auth.uid());
end $$;

-- Supplying recovery material opts into cutover; updates omit it.
create function public.beta_write_encrypted_backup(expected_revision bigint, sealed jsonb, recovery_material jsonb default null)
returns bigint language plpgsql security definer set search_path = '' as $$
declare
  account uuid := auth.uid();
  current_revision bigint;
  current_key text;
  next_revision bigint;
begin
  if not marinecast_private.active() then
    raise exception 'Active account required' using errcode='42501';
  end if;
  if expected_revision is null or expected_revision < 0 or expected_revision >= 9007199254740991
      or octet_length(sealed::text) > 13333600 then
    raise exception 'Invalid encrypted backup' using errcode='22023';
  end if;
  if jsonb_typeof(sealed) is distinct from 'object' then
    raise exception 'Invalid encrypted backup' using errcode='22023';
  end if;
  if not coalesce(sealed->'version'='1'::jsonb
      and (sealed - array['version','keyId','nonce','ciphertext'])='{}'::jsonb
      and sealed->>'keyId' ~ '^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$'
      and sealed->>'nonce' ~ '^[A-Za-z0-9+/]{16}$'
      and translate(rtrim(sealed->>'ciphertext','='),'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/','')=''
      and length(sealed->>'ciphertext') - length(rtrim(sealed->>'ciphertext','=')) <= 2
      and length(sealed->>'ciphertext') between 24 and 13333356
      and length(sealed->>'ciphertext') % 4 = 0, false) then
    raise exception 'Invalid encrypted backup' using errcode='22023';
  end if;
  if recovery_material is not null then
    if jsonb_typeof(recovery_material) is distinct from 'object' then
      raise exception 'Invalid recovery envelope' using errcode='22023';
    end if;
    if not coalesce(recovery_material->'version'='1'::jsonb
        and (recovery_material - array['version','keyId','salt','nonce','wrapped'])='{}'::jsonb
        and recovery_material->>'keyId'=sealed->>'keyId'
        and recovery_material->>'salt' ~ '^[A-Za-z0-9+/]{22}==$'
        and recovery_material->>'nonce' ~ '^[A-Za-z0-9+/]{16}$'
        and recovery_material->>'wrapped' ~ '^[A-Za-z0-9+/]{64}$', false) then
      raise exception 'Invalid recovery envelope' using errcode='22023';
    end if;
  end if;

  perform pg_advisory_xact_lock(hashtextextended(account::text, 0));
  next_revision := expected_revision + 1;
  select revision,envelope->>'keyId' into current_revision,current_key
    from marinecast_private.encrypted_backups where user_id=account;
  if found then
    if recovery_material is not null or current_revision <> expected_revision then return null; end if;
    if current_key <> sealed->>'keyId' then
      raise exception 'Unexpected encrypted backup key' using errcode='22023';
    end if;
    update marinecast_private.encrypted_backups set revision=next_revision,envelope=sealed where user_id=account;
  else
    if recovery_material is null then return null; end if;
    select revision into current_revision from public.fishing_backups where user_id=account;
    if coalesce(current_revision,0) <> expected_revision then return null; end if;
    insert into marinecast_private.encrypted_backups values(account,next_revision,sealed,recovery_material);
    delete from public.fishing_backups where user_id=account;
  end if;
  return next_revision;
end $$;

revoke all on function public.beta_read_encrypted_backup(),
  public.beta_write_encrypted_backup(bigint,jsonb,jsonb) from public, anon, authenticated;
grant execute on function public.beta_read_encrypted_backup(),
  public.beta_write_encrypted_backup(bigint,jsonb,jsonb) to authenticated;
