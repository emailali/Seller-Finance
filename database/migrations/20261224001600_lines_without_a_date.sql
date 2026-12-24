-- A settlement can leave the posted date empty. Such a line belongs to the period of its statement, and no day is made
-- up for it. The statement keeps its period, which is required.
alter table app.statement_lines alter column posted_on drop not null;
-- With no day, the older check would let a time through.
alter table app.statement_lines add constraint statement_lines_time_has_day check (posted_at is null or posted_on is not null);
