-- People who ask for an invitation on the public page.
--
-- They are not members and belong to no organization, so they get a schema of their own. The backend can add a lead through
-- one function and can read none, so nobody who gets into the API can list them. The product owner reads the table in the
-- Supabase dashboard (schema `outreach`), or gets each lead by email if that is set up. Never add this schema to the
-- exposed schemas of the Data API.

create schema outreach;
revoke all on schema outreach from public;

create table outreach.leads (
  id uuid primary key default gen_random_uuid(),
  created_at timestamptz not null default now(),
  name text not null check (name = btrim(name) and char_length(name) between 1 and 100),
  email text not null check (email = lower(btrim(email)) and char_length(email) between 3 and 254),
  region text not null check (char_length(region) between 1 and 40),
  marketplace text check (char_length(marketplace) between 1 and 40),
  notes text check (char_length(notes) between 1 and 2000),
  -- Which part of the site was open, such as "welcome" or "analytics". Never a figure.
  source text not null check (source ~ '^[a-z_-]{1,40}$'),
  emailed_at timestamptz
);
create index leads_created_at_idx on outreach.leads (created_at);
alter table outreach.leads enable row level security;
revoke all on outreach.leads from public;

-- Null means that the very same message is already here, so a double click or a retry saves and sends nothing twice.
-- The limit for one day keeps a flood from filling the database. It raises P0001, which nothing else in here does.
create function outreach.save_lead(
  lead_name text, lead_email text, lead_region text, lead_marketplace text, lead_notes text, lead_source text
) returns uuid
  language plpgsql security definer
  set search_path = pg_catalog
as $$
declare
  saved uuid;
begin
  perform pg_advisory_xact_lock(hashtextextended('outreach.leads', 0));
  if exists (
    select from outreach.leads as lead
    where lead.created_at > now() - interval '24 hours' and lead.email = lead_email
      and lead.notes is not distinct from lead_notes and lead.source = lead_source
  ) then
    return null;
  end if;
  if (select count(*) from outreach.leads as lead where lead.created_at > now() - interval '24 hours') >= 500 then
    raise exception 'too many leads today';
  end if;
  insert into outreach.leads (name, email, region, marketplace, notes, source)
  values (lead_name, lead_email, lead_region, lead_marketplace, lead_notes, lead_source)
  returning id into saved;
  return saved;
end
$$;

create function outreach.lead_was_emailed(lead_id uuid) returns void
  language sql security definer
  set search_path = pg_catalog
as $$
  update outreach.leads set emailed_at = now() where id = lead_id and emailed_at is null
$$;

revoke all on function
  outreach.save_lead(text, text, text, text, text, text), outreach.lead_was_emailed(uuid)
from public;
grant usage on schema outreach to app_backend;
grant execute on function
  outreach.save_lead(text, text, text, text, text, text), outreach.lead_was_emailed(uuid)
to app_backend;
