-- Rolls back 20261225002200_leads_can_be_sent_again.sql, with the function of migration 21.
create or replace function outreach.save_lead(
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
