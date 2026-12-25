-- A message whose email failed can be sent again. Before, the second try found the saved message and stopped without an
-- email, which would now look like a success to the person who wrote.
--
-- Null still means that the very same message is here and was emailed. Every field counts, so a corrected name or region is
-- a message of its own.

create or replace function outreach.save_lead(
  lead_name text, lead_email text, lead_region text, lead_marketplace text, lead_notes text, lead_source text
) returns uuid
  language plpgsql security definer
  set search_path = pg_catalog
as $$
declare
  saved uuid;
  emailed boolean;
begin
  perform pg_advisory_xact_lock(hashtextextended('outreach.leads', 0));
  select lead.id, lead.emailed_at is not null into saved, emailed
  from outreach.leads as lead
  where lead.created_at > now() - interval '24 hours' and lead.email = lead_email and lead.source = lead_source
    and lead.name = lead_name and lead.region = lead_region
    and lead.marketplace is not distinct from lead_marketplace and lead.notes is not distinct from lead_notes
  order by lead.emailed_at is null, lead.created_at desc
  limit 1;
  if saved is not null then
    return case when emailed then null else saved end;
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
