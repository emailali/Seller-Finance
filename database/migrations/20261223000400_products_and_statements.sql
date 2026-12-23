-- Tables 7 to 15: statements, statement_lines, order_lines, payouts, payout_confirmations,
-- quarantined_lines, products, product_listings, product_costs. Created in dependency order.

create table app.products (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references app.organizations (id) on delete restrict,
  sku text not null check (char_length(btrim(sku)) between 1 and 100),
  name text not null default '' check (char_length(name) <= 300),
  created_at timestamptz not null default now(),
  archived_at timestamptz,
  unique (organization_id, id),
  unique (organization_id, sku)
);

create table app.product_listings (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references app.organizations (id) on delete restrict,
  marketplace_account_id uuid not null,
  marketplace_sku text not null check (char_length(btrim(marketplace_sku)) between 1 and 100),
  product_id uuid, -- empty until a member joins the listing to a product
  created_at timestamptz not null default now(),
  unique (organization_id, id),
  unique (organization_id, marketplace_account_id, marketplace_sku),
  foreign key (organization_id, marketplace_account_id)
    references app.marketplace_accounts (organization_id, id) on delete restrict,
  foreign key (organization_id, product_id)
    references app.products (organization_id, id) on delete restrict
);
create index product_listings_product_idx on app.product_listings (organization_id, product_id);

-- A cost applies from effective_from until the next one. A correction voids the old row and adds a new one.
create table app.product_costs (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references app.organizations (id) on delete restrict,
  product_id uuid not null,
  unit_cost app.statement_amount not null check (unit_cost >= 0),
  currency char(3) not null default 'AED' check (currency = 'AED'),
  effective_from date not null,
  created_by uuid not null,
  created_at timestamptz not null default now(),
  voided_at timestamptz,
  voided_by uuid,
  unique (organization_id, id),
  foreign key (organization_id, product_id)
    references app.products (organization_id, id) on delete restrict,
  foreign key (organization_id, created_by)
    references app.organization_members (organization_id, user_id) on delete restrict,
  foreign key (organization_id, voided_by)
    references app.organization_members (organization_id, user_id) on delete restrict,
  constraint product_costs_void_is_complete check (num_nonnulls(voided_at, voided_by) in (0, 2))
);
create unique index product_costs_one_live_idx
  on app.product_costs (organization_id, product_id, effective_from) where voided_at is null;
create index product_costs_product_idx on app.product_costs (organization_id, product_id);
create index product_costs_created_by_idx on app.product_costs (organization_id, created_by);
create index product_costs_voided_by_idx on app.product_costs (organization_id, voided_by);

-- Statement facts are never edited. A corrected upload marks the old rows as superseded.
create table app.statements (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references app.organizations (id) on delete restrict,
  marketplace_account_id uuid not null,
  upload_batch_id uuid not null,
  statement_ref app.marketplace_ref not null,
  period_start date not null,
  period_end date not null,
  opening_balance app.statement_amount,
  closing_balance app.statement_amount,
  stated_total app.statement_amount,
  currency char(3) not null check (currency = 'AED'),
  created_at timestamptz not null default now(),
  superseded_at timestamptz,
  unique (organization_id, id),
  foreign key (organization_id, marketplace_account_id)
    references app.marketplace_accounts (organization_id, id) on delete restrict,
  foreign key (organization_id, upload_batch_id)
    references app.upload_batches (organization_id, id) on delete restrict,
  constraint statements_period check (period_end >= period_start)
);
create unique index statements_one_live_idx
  on app.statements (organization_id, marketplace_account_id, statement_ref, period_start, period_end)
  where superseded_at is null;
create index statements_account_idx on app.statements (organization_id, marketplace_account_id);
create index statements_batch_idx on app.statements (organization_id, upload_batch_id);

create table app.order_lines (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references app.organizations (id) on delete restrict,
  marketplace_account_id uuid not null,
  upload_file_id uuid not null,
  row_number integer not null check (row_number >= 1),
  order_ref app.marketplace_ref not null,
  marketplace_sku text not null check (char_length(btrim(marketplace_sku)) between 1 and 100),
  product_listing_id uuid,
  quantity integer not null check (quantity > 0),
  sold_on date not null,
  amount_ex_vat app.statement_amount,
  vat_amount app.statement_amount,
  amount_inc_vat app.statement_amount not null,
  currency char(3) not null check (currency = 'AED'),
  created_at timestamptz not null default now(),
  superseded_at timestamptz,
  unique (organization_id, id),
  unique (organization_id, upload_file_id, row_number),
  foreign key (organization_id, marketplace_account_id)
    references app.marketplace_accounts (organization_id, id) on delete restrict,
  foreign key (organization_id, upload_file_id)
    references app.upload_files (organization_id, id) on delete restrict,
  foreign key (organization_id, product_listing_id)
    references app.product_listings (organization_id, id) on delete restrict,
  constraint order_lines_vat_adds_up check (
    num_nonnulls(amount_ex_vat, vat_amount) = 0
    or (num_nonnulls(amount_ex_vat, vat_amount) = 2 and amount_ex_vat + vat_amount = amount_inc_vat)
  )
);
comment on column app.order_lines.order_ref is
  'Marketplace order reference, kept for reconciliation only. Buyer names, emails, phones and addresses are never stored.';
create index order_lines_account_date_idx on app.order_lines (organization_id, marketplace_account_id, sold_on);
create index order_lines_order_ref_idx on app.order_lines (organization_id, order_ref);
create index order_lines_listing_idx on app.order_lines (organization_id, product_listing_id);

-- A row in a file can hold several movements, so component tells them apart.
create table app.statement_lines (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references app.organizations (id) on delete restrict,
  statement_id uuid not null,
  upload_file_id uuid not null,
  row_number integer not null check (row_number >= 1),
  component smallint not null default 1 check (component >= 1),
  order_line_id uuid,
  order_ref app.marketplace_ref,
  line_type text not null check (line_type in (
    'sale', 'refund', 'fee', 'vat', 'reserve_held', 'reserve_released', 'adjustment'
  )),
  fee_name text check (char_length(fee_name) between 1 and 120 and fee_name !~ '@'),
  posted_at timestamptz,
  posted_on date not null,
  amount_ex_vat app.statement_amount,
  vat_amount app.statement_amount,
  amount_inc_vat app.statement_amount not null,
  vat_rate numeric(6, 4) check (vat_rate >= 0 and vat_rate <= 1),
  vat_treatment text not null check (vat_treatment in ('standard', 'zero_rated', 'exempt', 'out_of_scope', 'unknown')),
  vat_source text check (vat_source in ('statement', 'derived')),
  currency char(3) not null check (currency = 'AED'),
  created_at timestamptz not null default now(),
  unique (organization_id, id),
  unique (organization_id, upload_file_id, row_number, component),
  foreign key (organization_id, statement_id)
    references app.statements (organization_id, id) on delete restrict,
  foreign key (organization_id, upload_file_id)
    references app.upload_files (organization_id, id) on delete restrict,
  foreign key (organization_id, order_line_id)
    references app.order_lines (organization_id, id) on delete restrict,
  constraint statement_lines_uae_date check (
    posted_at is null or posted_on = (posted_at at time zone 'Asia/Dubai')::date
  ),
  constraint statement_lines_vat_adds_up check (
    num_nonnulls(amount_ex_vat, vat_amount, vat_source) = 0
    or (num_nonnulls(amount_ex_vat, vat_amount, vat_source) = 3 and amount_ex_vat + vat_amount = amount_inc_vat)
  ),
  constraint statement_lines_unknown_vat_is_not_guessed check (vat_treatment <> 'unknown' or vat_amount is null)
);
create index statement_lines_statement_idx on app.statement_lines (organization_id, statement_id, posted_on);
create index statement_lines_order_line_idx on app.statement_lines (organization_id, order_line_id);

create table app.payouts (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references app.organizations (id) on delete restrict,
  statement_id uuid not null,
  payout_ref app.marketplace_ref not null,
  amount app.statement_amount not null,
  paid_on date,
  currency char(3) not null check (currency = 'AED'),
  created_at timestamptz not null default now(),
  unique (organization_id, id),
  unique (organization_id, statement_id, payout_ref),
  foreign key (organization_id, statement_id)
    references app.statements (organization_id, id) on delete restrict
);

create table app.payout_confirmations (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references app.organizations (id) on delete restrict,
  payout_id uuid not null,
  bank_amount app.statement_amount not null,
  received_on date not null,
  currency char(3) not null default 'AED' check (currency = 'AED'),
  confirmed_by uuid not null,
  created_at timestamptz not null default now(),
  voided_at timestamptz,
  voided_by uuid,
  unique (organization_id, id),
  foreign key (organization_id, payout_id)
    references app.payouts (organization_id, id) on delete restrict,
  foreign key (organization_id, confirmed_by)
    references app.organization_members (organization_id, user_id) on delete restrict,
  foreign key (organization_id, voided_by)
    references app.organization_members (organization_id, user_id) on delete restrict,
  constraint payout_confirmations_void_is_complete check (num_nonnulls(voided_at, voided_by) in (0, 2))
);
create unique index payout_confirmations_one_live_idx
  on app.payout_confirmations (organization_id, payout_id) where voided_at is null;
create index payout_confirmations_payout_idx on app.payout_confirmations (organization_id, payout_id);
create index payout_confirmations_confirmed_by_idx on app.payout_confirmations (organization_id, confirmed_by);
create index payout_confirmations_voided_by_idx on app.payout_confirmations (organization_id, voided_by);

-- Typed, allowlisted fields only. There is deliberately no column for the raw row.
create table app.quarantined_lines (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references app.organizations (id) on delete restrict,
  upload_file_id uuid not null,
  statement_id uuid,
  row_number integer not null check (row_number >= 1),
  reason text not null check (reason in (
    'unknown_line_type', 'unreadable_amount', 'unreadable_date', 'unsupported_currency', 'vat_mismatch'
  )),
  order_ref app.marketplace_ref,
  marketplace_sku text check (char_length(marketplace_sku) between 1 and 100 and marketplace_sku !~ '@'),
  fee_name text check (char_length(fee_name) between 1 and 120 and fee_name !~ '@'),
  posted_on date,
  amount app.statement_amount, -- empty when it could not be read
  currency_text text check (currency_text ~ '^[A-Za-z]{1,10}$'),
  created_at timestamptz not null default now(),
  resolution text check (resolution in ('rule', 'member')),
  resolved_rule_version text check (char_length(resolved_rule_version) between 1 and 64),
  resolved_by uuid,
  resolved_at timestamptz,
  unique (organization_id, id),
  unique (organization_id, upload_file_id, row_number),
  foreign key (organization_id, upload_file_id)
    references app.upload_files (organization_id, id) on delete restrict,
  foreign key (organization_id, statement_id)
    references app.statements (organization_id, id) on delete restrict,
  foreign key (organization_id, resolved_by)
    references app.organization_members (organization_id, user_id) on delete restrict,
  constraint quarantined_lines_resolution_is_complete check (
    (resolution is null and num_nonnulls(resolved_at, resolved_by, resolved_rule_version) = 0)
    or (resolution = 'rule' and resolved_at is not null and resolved_rule_version is not null and resolved_by is null)
    or (resolution = 'member' and resolved_at is not null and resolved_by is not null and resolved_rule_version is null)
  )
);
create index quarantined_lines_statement_idx on app.quarantined_lines (organization_id, statement_id);
create index quarantined_lines_resolved_by_idx on app.quarantined_lines (organization_id, resolved_by);
create index quarantined_lines_open_idx on app.quarantined_lines (organization_id) where resolution is null;
