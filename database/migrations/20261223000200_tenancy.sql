-- Tables 1 to 3: organizations, organization_members, marketplace_accounts.

create table app.organizations (
  id uuid primary key default gen_random_uuid(),
  name text not null check (char_length(btrim(name)) between 1 and 200),
  created_at timestamptz not null default now()
);

create table app.organization_members (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references app.organizations (id) on delete restrict,
  user_id uuid not null,
  role text not null check (role in ('owner', 'accountant', 'viewer')),
  created_at timestamptz not null default now(),
  removed_at timestamptz,
  unique (organization_id, id),
  unique (organization_id, user_id)
);
comment on column app.organization_members.user_id is
  'Identity of the signed-in user. Members are removed with removed_at and never deleted, because history refers to them.';
create index organization_members_user_idx on app.organization_members (user_id) where removed_at is null;

create table app.marketplace_accounts (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references app.organizations (id) on delete restrict,
  marketplace text not null check (marketplace in ('amazon_ae', 'noon')),
  display_name text not null check (char_length(btrim(display_name)) between 1 and 120),
  created_at timestamptz not null default now(),
  archived_at timestamptz,
  unique (organization_id, id),
  unique (organization_id, marketplace, display_name)
);
