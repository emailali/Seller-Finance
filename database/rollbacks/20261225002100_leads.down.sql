-- Rolls back 20261225002100_leads.sql. Refuses to run once a lead is saved, because they are real people who wrote.
set local row_security = off;
do $$
begin
  if exists (select from outreach.leads) then
    raise exception 'outreach.leads is not empty. Roll forward instead.';
  end if;
end
$$;
drop schema outreach cascade;
