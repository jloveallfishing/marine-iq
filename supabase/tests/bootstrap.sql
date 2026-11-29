-- Minimal local substitutes for the Supabase auth and storage schemas.
create role anon;
create role authenticated;
create role service_role;
create schema auth;
create schema storage;
create table auth.users (id uuid primary key, email text, invited_at timestamptz, confirmed_at timestamptz);
create function auth.uid() returns uuid language sql stable as
$$ select (current_setting('request.jwt.claims',true)::jsonb->>'sub')::uuid $$;
create function auth.jwt() returns jsonb language sql stable as
$$ select current_setting('request.jwt.claims',true)::jsonb $$;
grant usage on schema auth,storage to authenticated,anon;
create table storage.buckets (id text primary key,name text,public boolean,file_size_limit bigint,allowed_mime_types text[]);
create table storage.objects (bucket_id text references storage.buckets,name text,primary key(bucket_id,name));
alter table storage.objects enable row level security;
grant select,insert on storage.objects to authenticated;
