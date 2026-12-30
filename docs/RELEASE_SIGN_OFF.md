# Release sign-off (Day 30)

State on 2026-12-26 (UTC). **Decision proposed: stay on staging with invented data.** The build is complete. The points below need the product
owner, and real seller data may not enter before the first three are done.

## Where it stands

| | State |
| --- | --- |
| Days 1 to 29 of the plan | Done and live on staging |
| Technical lines of Gate S | 11 of 11 passed, evidence in `SECURITY_REVIEW.md` |
| Gate S | **Not passed.** The reviewer's sign-off is open |
| Check of real marketplace files | **Open**, 11 questions |
| Production | **Does not exist yet.** The addresses in use belong to staging |

While Gate S is open, the app keeps saying that the removal of raw files is planned, and the tests hold that wording in place.

## Before real seller data

- [ ] **Security reviewer signs off.** Give them `SECURITY_REVIEW.md` and `SECURITY_THREAT_MODEL.md`. Name and date: ______________________
- [ ] **Compare real exports**, from your own accounts, with the 11 questions under "Open checks on a live export" in
  `IMPLEMENTATION_TRACKER.md`. Do it on your computer. The files hold buyer data, so none may be uploaded or sent to anybody.
- [ ] **Decide on production:** its addresses, where the data may be kept, and paid plans:
  - Render: a paid instance for both services. A sleeping free one stops the cleanup and tells Google to stay away.
  - Supabase: a paid plan. The free one makes no automatic backups and pauses after about a week without use.
- [ ] **A tax adviser confirms** how long records must be kept, and the VAT wording.
- [ ] Privacy policy and terms for customers, from a lawyer. The app has neither yet.

## The day after the reviewer signs

1. Set up production with new keys, by the steps in `STAGING_SETUP.md`. It shares nothing with staging.
2. Run `migrate.sh up`, `migrate.sh verify`, `gate_s.sql` and **Check staging** against it.
3. Change the wording about raw files and its test together (`privacy-dialog.tsx`).
4. Invite the first customer by "A new customer" in `STAGING_SETUP.md`, and look at their first report together.

## Decision of the product owner

- [ ] Stay on staging  - [ ] Go to production

Name and date: ______________________
