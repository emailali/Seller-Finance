-- Rolls back 20261224001500_raw_file_cleanup.sql. No data is lost, but raw files are no longer deleted after 24 hours.
drop function app.raw_files_are_late();
drop function app.unexpected_raw_files(text[]);
drop function app.raw_file_is_deleted(uuid);
drop function app.raw_files_to_delete(uuid);
drop function app.expire_overdue_uploads();
