-- Run after migrations 00100–00300, before the fresh-schema policy tests.
begin;
insert into auth.users (id,email,confirmed_at) values
('00000000-0000-4000-8000-000000000091','owner@example.invalid',now()),
('00000000-0000-4000-8000-000000000092','angler@example.invalid',now());
update marinecast_private.accounts set is_owner=true
where user_id='00000000-0000-4000-8000-000000000091';
insert into marinecast_private.entitlements (user_id)
values ('00000000-0000-4000-8000-000000000092');
insert into public.fishing_backups (user_id,revision,backup) values
('00000000-0000-4000-8000-000000000092',7,
 '{"format":"marinecast-backup","version":2,"activeTrip":{"retained":2,"released":1}}');
