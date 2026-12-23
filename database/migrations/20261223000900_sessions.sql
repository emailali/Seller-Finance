-- Table 20: sessions. A session can be ended at once, unlike a signed token that carries its own expiry.

create table app.sessions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null,
  organization_id uuid, -- the organization the person is working in. Empty until one is chosen
  token_hash app.sha256_hex not null unique,
  csrf_token_hash app.sha256_hex not null,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  revoked_at timestamptz,
  foreign key (organization_id, user_id)
    references app.organization_members (organization_id, user_id) on delete restrict,
  constraint sessions_expiry check (expires_at > created_at and expires_at <= created_at + interval '7 days')
);
comment on table app.sessions is
  'Belongs to a user, not to an organization, so organization_id may be empty and the tenant policy does not apply.';
comment on column app.sessions.token_hash is 'Keyed hash of the cookie. The cookie itself is never stored.';
create index sessions_member_idx on app.sessions (organization_id, user_id);
create index sessions_live_user_idx on app.sessions (user_id) where revoked_at is null;

create function app.guard_session() returns trigger
  language plpgsql
  set search_path = pg_catalog
as $$
begin
  if tg_op = 'UPDATE' and old.revoked_at is not null then
    raise exception 'An ended session cannot change' using errcode = 'check_violation';
  end if;
  if new.organization_id is not null
     and (tg_op = 'INSERT' or new.organization_id is distinct from old.organization_id)
     and not exists (
       select from app.organization_members as member
       where member.organization_id = new.organization_id
         and member.user_id = new.user_id and member.removed_at is null
     ) then
    raise exception 'The user is not an active member' using errcode = 'insufficient_privilege';
  end if;
  return new;
end
$$;
create trigger sessions_guard before insert or update on app.sessions
  for each row execute function app.guard_session();

alter table app.sessions enable row level security;
alter table app.sessions force row level security;

-- The user is unknown until the session is read, so the backend presents the hash of the cookie instead. A session
-- can be read only by someone who has its cookie or is its user. The table cannot be listed.
create policy presented_or_own_session on app.sessions for select to app_backend
  using (
    token_hash = (select nullif(current_setting('app.session_token_hash', true), ''))
    or user_id = (select nullif(current_setting('app.user_id', true), '')::uuid)
  );
create policy create_own_session on app.sessions for insert to app_backend
  with check (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid));
create policy change_own_session on app.sessions for update to app_backend
  using (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid))
  with check (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid));

revoke all on function app.guard_session() from public;
grant select on app.sessions to app_backend;
grant insert (user_id, organization_id, token_hash, csrf_token_hash, expires_at) on app.sessions to app_backend;
grant update (organization_id, revoked_at) on app.sessions to app_backend;
