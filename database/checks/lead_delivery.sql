-- What became of the messages of the interest form. Shows no name, address or text, because the result ends up in a log.
\pset footer off
begin read only;
select count(*) as saved, count(emailed_at) as emailed, count(*) - count(emailed_at) as not_emailed from outreach.leads;
select to_char(created_at at time zone 'UTC', 'YYYY-MM-DD HH24:MI') as saved_at_utc, source,
       case when emailed_at is null then 'no' else to_char(emailed_at at time zone 'UTC', 'YYYY-MM-DD HH24:MI') end as emailed_at_utc
from outreach.leads order by created_at desc limit 20;
rollback;
