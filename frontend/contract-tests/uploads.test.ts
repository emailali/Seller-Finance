import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { beforeAll, test } from "vitest";
import { checkUpload, checkUploadFile, checkUploadList } from "@/lib/contract";
import {
  FILE_PROBLEMS, REPORT_PROBLEMS, REPORT_TYPES, SELLER_MARKETPLACES, UPLOAD_FILE_TYPES, UPLOAD_NEEDS, UPLOAD_STATES,
} from "@/lib/codes";
import { sumAmounts } from "@/lib/money";
import type { Upload } from "@/lib/types";
import { API_URL, Browser, checkError, join, newKey, newOwner, ORIGIN } from "./browser";

const UPLOAD = [
  "created_at", "currency", "currency_found", "currency_note", "currency_note_is_unread", "failure_code", "files", "id", "marketplace_account_id", "report_type", "state",
];
const FILE = ["created_at", "file_type", "id", "raw_deleted_at", "raw_expires_at", "refused_code", "sha256", "size_bytes"];
const TIME = /^\d{4}-\d\d-\d\dT[\d:.]+Z$/;
const UNKNOWN = "00000000-0000-4000-8000-000000000000";
const csv = (text = "order_ref,amount\nA-1,10.00\n") => new Blob([text], { type: "text/csv" });

/** Checks the body on the wire, because the client hands over what it parsed. */
function checkWire(value: unknown): Upload {
  const upload = checkUpload(value);
  assert.deepEqual(Object.keys(upload).sort(), UPLOAD);
  assert.match(upload.created_at, TIME);
  for (const file of upload.files) {
    assert.deepEqual(Object.keys(file).sort(), FILE);
    for (const time of [file.created_at, file.raw_expires_at, file.raw_deleted_at ?? file.created_at])
      assert.match(time, TIME);
  }
  return upload;
}

let owner: Browser;
beforeAll(async () => {
  owner = await newOwner();
});

test("start, add files, read back and cancel", async () => {
  const started = await owner.run((api) => api.startUpload());
  assert.equal(owner.last.status, 201);
  assert.deepEqual(checkWire(owner.last.json).files, []);
  assert.equal(started.state, "uploaded");

  const file = await owner.run((api) => api.addUploadFile(started.id, csv(), "csv"));
  assert.equal(owner.last.status, 201);
  assert.equal(file.sha256, createHash("sha256").update(await csv().text()).digest("hex"));
  assert.deepEqual([file.size_bytes, file.raw_deleted_at], [csv().size, null]);
  assert.equal(Date.parse(file.raw_expires_at) - Date.parse(file.created_at), 24 * 60 * 60 * 1000);

  const again = await owner.run((api) => api.addUploadFile(started.id, csv(), "csv"));
  assert.deepEqual([owner.last.status, checkUploadFile(again)], [200, file]);

  assert.deepEqual((await owner.run((api) => api.getUpload(started.id))).files, [file]);
  checkWire(owner.last.json);
  await owner.run((api) => api.listUploads());
  const { uploads, limits } = checkUploadList(owner.last.json);
  assert.deepEqual(checkWire(uploads[0]).files, [file]);
  assert.deepEqual(limits, { max_file_bytes: 20971520, max_files: 20, file_types: [...UPLOAD_FILE_TYPES] });

  const cancelled = await owner.run((api) => api.cancelUpload(started.id));
  checkWire(owner.last.json);
  assert.equal(cancelled.state, "cancelled");
  assert.ok(cancelled.files[0].raw_deleted_at);
  await owner.refused(409, /no longer takes files/, (api) => api.addUploadFile(started.id, csv(), "csv"));
});

test("inspect opens the files, and one bad file ends the upload", async () => {
  const good = await owner.run((api) => api.startUpload());
  const file = await owner.run((api) => api.addUploadFile(good.id, csv(), "csv"));
  const inspection = await owner.run((api) => api.inspectUpload(good.id));
  assert.equal(owner.last.status, 200);
  assert.equal(checkWire(inspection.upload).state, "inspected");
  assert.deepEqual(inspection.files, [{
    file_id: file.id, problem: null, encoding: "utf-8", delimiter: ",",
    sheets: [{
      name: null, is_hidden: false, rows: 2, columns: 2, header_row: 1, headers: ["order_ref", "amount"], formula_cells: 0,
      looks_like: ["text", "amount"],
    }],
  }]);

  const bad = await owner.run((api) => api.startUpload());
  await owner.refused(409, /Add one first/, (api) => api.inspectUpload(bad.id));
  await owner.run((api) => api.addUploadFile(bad.id, csv("one column\nonly"), "csv"));
  const refusal = await owner.run((api) => api.inspectUpload(bad.id));
  assert.deepEqual([refusal.upload.state, refusal.upload.failure_code], ["failed", "no_table"]);
  assert.deepEqual([refusal.files[0].problem?.code, refusal.files[0].sheets], ["no_table", []]);
  assert.match(refusal.files[0].problem!.detail, /two columns/);
  assert.ok(refusal.upload.files[0].raw_deleted_at);
  await owner.run((api) => api.cancelUpload(good.id));
});

const SETTLEMENT = [
  "settlement-id", "settlement-start-date", "settlement-end-date", "deposit-date", "total-amount", "currency",
  "transaction-type", "order-id", "amount-type", "amount-description", "amount", "posted-date", "sku",
  "quantity-purchased", "buyer-name",
].join("\t");

test("a report is identified and mapped, and unknown columns are dropped", async () => {
  const account = await owner.run((api) => api.addMarketplaceAccount("amazon_ae", "Main shop"));
  assert.equal(owner.last.status, 201);
  assert.deepEqual(await owner.run((api) => api.listMarketplaceAccounts()), [account]);
  await owner.refused(409, /already an account/, (api) => api.addMarketplaceAccount("amazon_ae", "Main shop"));

  const { id } = await owner.run((api) => api.startUpload());
  const file = await owner.run((api) => api.addUploadFile(id, csv(`${SETTLEMENT}\nS-1\t1`), "csv"));
  await owner.refused(409, /not ready/, (api) => api.identifyUpload(id, { accountId: account.id }));
  await owner.run((api) => api.inspectUpload(id));
  await owner.refused(404, /account was not found/, (api) => api.identifyUpload(id, { accountId: UNKNOWN }));
  const wrong = await owner.run((api) => api.identifyUpload(id, { accountId: account.id, report: "amazon_ae_all_orders" }));
  assert.deepEqual([wrong.needs, wrong.report_type, wrong.upload.state], ["columns", null, "inspected"]);
  const found = await owner.run((api) => api.identifyUpload(id, { accountId: account.id, currency: "AED" }));
  assert.equal(checkWire(found.upload).state, "identified");
  assert.deepEqual([found.report_type, found.files[0].file_id], ["amazon_ae_settlement_v2", file.id]);
  const { columns, is_used } = found.files[0].sheets[0];
  assert.deepEqual([is_used, columns.length], [true, 15]);
  assert.deepEqual(columns.filter((column) => !column.field), [
    { number: 15, header: "buyer-name", looks_like: "empty", field: null, suggested: null },
  ]);
  const mapped = await owner.run((api) => api.mapUpload(id));
  assert.equal(mapped.upload.state, "mapped");
  assert.deepEqual(mapped.files, found.files);
  await owner.run((api) => api.cancelUpload(id));

  const other = await owner.run((api) => api.startUpload());
  await owner.run((api) => api.addUploadFile(other.id, csv(), "csv"));
  await owner.run((api) => api.inspectUpload(other.id));
  const question = await owner.run((api) => api.identifyUpload(other.id, { accountId: account.id }));
  assert.deepEqual([question.upload.state, question.report_type, question.needs], ["inspected", null, "columns"]);
  const [sheet] = question.files[0].sheets;
  assert.deepEqual([question.files[0].problem, sheet.number, sheet.suggested_report], [null, 1, "amazon_ae_all_orders"]);
  await owner.run((api) => api.cancelUpload(other.id));
});

test("rows are read, shown and saved after a confirmation", async () => {
  const [account] = await owner.run((api) => api.listMarketplaceAccounts());
  // Two columns for one fee. A row in which they disagree is held.
  const headers = `${SETTLEMENT}\treferral-fee\treferral-fee-including-vat`;
  const row = (values: Record<string, string>) => headers.split("\t").map((name) => values[name] ?? "").join("\t");
  const facts = {
    "settlement-id": "S-1", "settlement-start-date": "2026-01-01", "settlement-end-date": "2026-01-14",
    "deposit-date": "2026-01-16", "total-amount": "88.00", currency: "AED",
  };
  const line = {
    "settlement-id": "S-1", "transaction-type": "Order", "order-id": "404-1", "amount-type": "ItemPrice",
    "posted-date": "2026-01-05", sku: "CUP", "buyer-name": "Fatima Example",
  };
  const validated = async (total: string) => {
    const { id } = await owner.run((api) => api.startUpload());
    const rows = [
      row({ ...facts, "total-amount": total }), row({ ...line, "amount-description": "Principal", amount: "100.00" }),
      row({ ...line, "amount-description": "Commission", amount: "-12.50", "referral-fee": "-1.00", "referral-fee-including-vat": "-9.00" }),
    ];
    await owner.run((api) => api.addUploadFile(id, csv([headers, ...rows].join("\n")), "csv"));
    await owner.run((api) => api.inspectUpload(id));
    await owner.run((api) => api.identifyUpload(id, { accountId: account.id }));
    await owner.refused(409, /not ready/, (api) => api.validateUpload(id));
    await owner.run((api) => api.mapUpload(id));
    return owner.run((api) => api.validateUpload(id));
  };
  const found = await validated("88.00");
  assert.equal(checkWire(found.upload).state, "validated");
  assert.deepEqual(found.rows, { read: 3, converted: 1, ignored: { statement_header: 1 }, held_for_review: 1 });
  const [statement] = found.converted.statements;
  assert.deepEqual([statement.balance, statement.read_total, statement.difference], ["failed", "87.50", "-0.50"]);
  assert.deepEqual(statement.totals, [{ line_type: "sale", lines: 1, amount: "100.00" }]);
  assert.deepEqual(found.converted.unmapped_labels, []);
  const [item] = found.held_for_review.items;
  assert.deepEqual([item.reason, item.action, item.amount, item.sheet_number, item.row_number], ["conflicting_columns", "classify", "-12.50", 1, 4]);
  assert.doesNotMatch(JSON.stringify(found), /Fatima/);
  assert.deepEqual(found.to_check_on_a_live_export.map((check) => check.code), ["date_format", "amazon_labels", "amazon_fee_vat"]);

  const { id } = found.upload;
  await owner.refused(409, /was not saved/, (api) => api.uploadResult(id));
  const preview = await owner.run((api) => api.previewUpload(id));
  assert.deepEqual(preview.converted, found.converted);
  assert.deepEqual(preview.replaces, { statements: [], order_lines: 0, side_records: 0 });
  assert.deepEqual(preview.dropped_columns[0].headers, ["buyer-name"]);
  assert.deepEqual([preview.missing_columns, preview.unused_sheets], [[], []]);
  const fingerprint = preview.preview_fingerprint ?? "";
  await owner.refused(409, /not the preview/, (api) => api.confirmUpload(id, "0".repeat(64), "confirm-contract-1", { currency: "AED" }));
  await owner.refused(422, /./, (api) => api.confirmUpload(id, "nonsense", "confirm-contract-1", { currency: "AED" }));
  const result = await owner.run((api) => api.confirmUpload(id, fingerprint, "confirm-contract-1", { currency: "AED" }));
  assert.equal(checkWire(result.upload).state, "processed");
  assert.deepEqual([result.converted, result.held_for_review], [preview.converted, preview.held_for_review]);
  assert.deepEqual(await owner.run((api) => api.confirmUpload(id, fingerprint, "confirm-contract-1", { currency: "AED" })), result);
  assert.deepEqual(await owner.run((api) => api.uploadResult(id)), result);

  // By hand: the same types and the same rules on both sides of the wire
  const waiting = await owner.run((api) => api.heldRows(id));
  assert.deepEqual([waiting.can_change, waiting.waiting, waiting.decided, waiting.rows.length], [true, 1, 0, 1]);
  const [heldRow] = waiting.rows;
  assert.deepEqual([heldRow.amount, heldRow.action, heldRow.decision], ["-12.50", "classify", null]);
  await owner.refused(422, /needs no amount/, (api) => api.decideHeldRows(id, [heldRow.id], "left_out", "-1.00"));
  const decided = await owner.run((api) => api.decideHeldRows(id, [heldRow.id], "commission", null));
  assert.deepEqual([decided.waiting, decided.rows[0].decision?.classification], [0, "commission"]);

  const unclear = await validated("");
  assert.equal(unclear.upload.state, "validated");
  assert.equal(unclear.converted.statements[0].balance, "not_possible");
  const newer = await owner.run((api) => api.previewUpload(unclear.upload.id));
  assert.deepEqual(newer.replaces.statements, [{ statement_ref: "S-1", lines: 1, total: "100.00", currency: "AED" }]);
  assert.equal(newer.rebuild, null);
  assert.deepEqual(newer.decisions.map((item) => [item.fate, item.classification]), [["kept", "commission"]]);
  await owner.run((api) => api.cancelUpload(unclear.upload.id));
  await owner.run((api) => api.reopenHeldRows(id, [heldRow.id]));

  // The same file again, while a row of it waits
  const { upload: second } = await validated("88.00");
  const again = await owner.run((api) => api.previewUpload(second.id));
  assert.deepEqual([again.rebuild?.replaced_uploads, again.rebuild?.changes_nothing], [[id], true]);
  await owner.refused(409, /exactly as before/, (api) =>
    api.confirmUpload(again.upload.id, again.preview_fingerprint ?? "", "confirm-contract-2", { currency: "AED" }));
  await owner.run((api) => api.cancelUpload(again.upload.id));
});

test("columns are matched once, a label is named, and a saved file can be replaced", async () => {
  const other = await newOwner("Unusual Trading");
  const account = await other.run((api) => api.addMarketplaceAccount("amazon_ae", "Unusual shop"));
  const opened = async (text: string) => {
    const { id } = await other.run((api) => api.startUpload());
    const file = await other.run((api) => api.addUploadFile(id, csv(text), "csv"));
    await other.run((api) => api.inspectUpload(id));
    return { id, file };
  };
  const previewed = async (id: string) => {
    await other.run((api) => api.mapUpload(id));
    await other.run((api) => api.validateUpload(id));
    return other.run((api) => api.previewUpload(id));
  };
  const text = "Foo,Bar,Baz,Qux\n2026-01-20,404-7,40.00,Fatima Example\n";
  const { id, file } = await opened(text);
  const asked = await other.run((api) => api.identifyUpload(id, { accountId: account.id }));
  assert.deepEqual([asked.needs, asked.files[0].sheets[0].columns.map((column) => [column.number, column.header, column.looks_like])],
    ["columns", [[1, "Foo", "date"], [2, "Bar", "text"], [3, "Baz", "amount"], [4, "Qux", "text"]]]);
  const match = {
    accountId: account.id, report: "refund_log" as const,
    sheets: [{ file_id: file.id, sheet_number: 1, is_used: true, columns: { 1: "happened_on", 2: "order_ref", 3: "amount" } }],
  };
  assert.equal((await other.run((api) => api.identifyUpload(id, match))).needs, "currency");
  const found = await other.run((api) => api.identifyUpload(id, { ...match, currency: "AED" }));
  assert.deepEqual([found.needs, found.report_type, found.files[0].sheets[0].columns.map((column) => column.field)],
    [null, "refund_log", ["happened_on", "order_ref", "amount", null]]);
  const preview = await previewed(id);
  assert.deepEqual([preview.rows.converted, preview.can_repeat, preview.dropped_columns[0].headers], [1, false, ["Qux"]]);
  assert.doesNotMatch(JSON.stringify(preview), /Fatima/);
  await other.run((api) => api.confirmUpload(id, preview.preview_fingerprint!, newKey(), { currency: "AED" }));

  const { id: second } = await opened(text);
  const known = await other.run((api) => api.identifyUpload(second, { accountId: account.id }));
  assert.deepEqual([known.needs, known.report_type, known.files[0].problem?.code], ["replace", "refund_log", "already_processed"]);
  await other.run((api) => api.identifyUpload(second, { accountId: account.id, currency: "AED", replace: true }));
  const again = await previewed(second);
  assert.deepEqual([again.can_repeat, again.rebuild?.changes_nothing, again.rebuild?.replaced_uploads], [true, true, [id]]);
  const saved = await other.run((api) => api.confirmUpload(second, again.preview_fingerprint!, newKey(), { currency: "AED", rebuildAnyway: true }));
  assert.equal(saved.upload.state, "processed");

  const cells = ["S-9", "2026-01-01", "2026-01-14", "2026-01-16", "", "AED", "Order", "404-9", "ItemPrice", "Never seen", "-12.50", "2026-01-05", "CUP", "", ""];
  const { id: third } = await opened(`${SETTLEMENT}\n${cells.join("\t")}\n`);
  await other.run((api) => api.identifyUpload(third, { accountId: account.id }));
  const shown = await previewed(third);
  const label = "Order / ItemPrice / Never seen";
  assert.deepEqual(shown.converted.unmapped_labels, [{ label, rows: 1, amount: "-12.50" }]);
  assert.deepEqual(shown.converted.totals, [{ line_type: "unmapped", lines: 1, amount: "-12.50" }]);
  await other.run((api) => api.confirmUpload(third, shown.preview_fingerprint!, newKey(), { currency: "AED", labels: [{ label, classification: "commission" }] }));
  const { waiting, decided, rows } = await other.run((api) => api.heldRows(third));
  assert.deepEqual([waiting, decided, rows[0].decision?.classification, rows[0].decision?.amount], [0, 1, "commission", "-12.50"]);
});

test("the analytics show what was saved, and nothing that was held", async () => {
  const january = { from: "2026-01-01", to: "2026-01-31", marketplace: "all" } as const;
  const found = await owner.run((api) => api.getAnalytics(january));
  assert.ok(found);
  assert.equal(found.health.state, "discrepancy");
  const { gross_sales, net_payout, held } = found.figures;
  assert.deepEqual([gross_sales.amount, net_payout.amount, net_payout.status], ["100.00", "100.00", "discrepancy"]);
  assert.deepEqual([held.rows, held.rows_read, held.percent, held.amount], [1, 2, "50.0", "-12.50"]);
  const [row] = found.statements;
  assert.deepEqual([row.statement_ref, row.balance, row.difference, row.ended_on], ["S-1", "failed", "-0.50", "2026-01-14"]);
  assert.deepEqual(found.points.map((point) => [point.to, point.net_payout, point.held_rows]), [["2026-01-14", "100.00", 1]]);

  const noon = await owner.run((api) => api.getAnalytics({ ...january, marketplace: "noon" }));
  assert.deepEqual([noon?.health.state, noon?.statements, noon?.latest_statement_on], ["empty", [], null]);
  const later = await owner.run((api) => api.getAnalytics({ ...january, from: "2026-02-01", to: "2026-02-28" }));
  assert.deepEqual([later?.health.state, later?.latest_statement_on], ["empty", "2026-01-14"]);
  assert.deepEqual(later?.previous_period, { from: "2026-01-01", to: "2026-01-31" });
  await owner.refused(422, /first date/, (api) => api.getAnalytics({ ...january, to: "2025-01-01" }));
});

test("the overview has the payout of the analytics, and a flag for each open question", async () => {
  const january = { from: "2026-01-01", to: "2026-01-31", marketplace: "all" } as const;
  const overview = await owner.run((api) => api.getOverview(january));
  assert.ok(overview);
  assert.deepEqual([overview.expected_payout.amount, overview.expected_payout.status], ["100.00", "discrepancy"]);
  assert.deepEqual([overview.statements, overview.held_rows, overview.is_sample], [1, 1, false]);
  assert.ok(overview.expected_payout.reasons.includes("held_rows"));
  // Both ends of the bridge add up to the payout, whatever the VAT is. Less contribution goes with more VAT.
  const steps = overview.payout_bridge.filter(({ key }) => key !== "before_reserves" && key !== "payout");
  const [contribution, ...others] = steps;
  assert.equal(contribution.key, "contribution");
  assert.equal(sumAmounts([contribution.lowest, ...others.map((step) => step.highest)]), "100.00");
  assert.equal(sumAmounts([contribution.highest, ...others.map((step) => step.lowest)]), "100.00");

  const flags = await owner.run((api) => api.listAdvisorFlags(january));
  assert.ok(flags);
  const kinds = flags.map((flag) => flag.kind);
  for (const kind of ["statement_mismatch", "quarantined_lines", "missing_cogs", "unconfirmed_payout"] as const)
    assert.ok(kinds.includes(kind), `${kind} of ${kinds}`);
  assert.ok(!kinds.includes("unknown"));
  assert.equal(flags.find((flag) => flag.kind === "quarantined_lines")?.amount, "-12.50");
});

test("orders, a list and a file that is set aside", async () => {
  const january = { from: "2026-01-01", to: "2026-01-31", marketplace: "all" } as const;
  const before = await owner.run((api) => api.listOrders(january));
  assert.ok(before);
  const { strip } = before;
  assert.equal(strip.net_payout, "100.00");
  assert.equal(sumAmounts([...strip.stages.map((row) => row.net_in_range), strip.without_order]), strip.net_payout);
  const [item] = before.items;
  assert.deepEqual([item.match, item.match_reasons, item.order_price], ["unmatched", ["no_orders_export"], null]);

  const { id } = await owner.run((api) => api.startUpload());
  await owner.run((api) => api.addUploadFile(id, csv(
    `Refund ID,Order ID,SKU,Refund Date,Refund Status,Refund Amount,Currency\nR-1,${item.order_ref},${item.sku ?? ""},2026-01-20,Teleported,40,AED\n`,
  ), "csv"));
  await owner.run((api) => api.addUploadFile(id, csv("nothing\nof use\n"), "csv"));
  await owner.run((api) => api.inspectUpload(id));
  const found = await owner.run((api) => api.identifyUpload(id, { accountId: item.account_id }));
  assert.equal(found.report_type, "refund_log");
  assert.deepEqual(checkWire(found.upload).files.map((file) => file.refused_code), [null, "no_table"]);
  await owner.run((api) => api.mapUpload(id));
  await owner.run((api) => api.validateUpload(id));
  const preview = await owner.run((api) => api.previewUpload(id));
  assert.deepEqual(preview.converted.side_records, [
    { kind: "refund", state: "unknown", rows: 1, amount: "-40.00", rows_without_amount: 0 },
  ]);
  await owner.run((api) => api.confirmUpload(id, preview.preview_fingerprint!, newKey(), { currency: "AED" }));

  const after = await owner.run((api) => api.listOrders({ ...january, stage: "refund_pending", search: item.order_ref }));
  assert.deepEqual([after?.total, after?.items[0].stage_reason, after?.strip.net_payout], [1, "refund_status_unknown", "100.00"]);
  const detail = await owner.run((api) => api.getOrder(item.account_id, item.order_ref, "AED"));
  assert.deepEqual(detail.records.map((row) => [row.status_text, row.amount]), [["Teleported", "-40.00"]]);
  assert.equal(detail.items[0].net_total, "100.00");
  await owner.refused(404, /not found/, (api) => api.getOrder(UNKNOWN, item.order_ref, "AED"));
});

test("a payout is confirmed at the bank, and taken back", async () => {
  const january = { from: "2026-01-01", to: "2026-01-31", marketplace: "all" } as const;
  const page = await owner.run((api) => api.getPayouts(january));
  assert.ok(page);
  const [row] = page.payouts;
  // The bank is compared with what the statement says it pays, and not with what its rows add up to
  assert.deepEqual([row.payout_ref, row.net_payout, row.expected, row.expected_from], ["S-1", "100.00", "88.00", "statement"]);
  assert.deepEqual([row.state, row.report_check, row.confirmation], ["waiting", "failed", null]);
  assert.deepEqual([page.totals.received, page.totals.waiting_amount], [null, "88.00"]);

  await owner.refused(409, /./, (api) => api.confirmPayout({ ...row, expected: "87.00" }, "80.00", "2026-01-17", "AED"));
  await owner.refused(422, /./, (api) => api.confirmPayout(row, "80.001", "2026-01-17", "AED"));
  await owner.refused(404, /./, (api) => api.confirmPayout({ ...row, payout_ref: "S-9" }, "80.00", "2026-01-17", "AED"));
  const said = await owner.run((api) => api.confirmPayout(row, "80.00", "2026-01-17", "AED"));
  assert.deepEqual([said.state, said.confirmation?.difference], ["differs", "-8.00"]);
  const flags = await owner.run((api) => api.listAdvisorFlags(january));
  assert.equal(flags?.find((flag) => flag.kind === "bank_mismatch")?.target, "payouts");
  assert.equal((await owner.run((api) => api.getAnalytics(january)))?.figures.net_payout.amount, "100.00");

  await owner.run((api) => api.takeBackPayout(said, "AED"));
  const after = await owner.run((api) => api.getPayouts(january));
  assert.deepEqual([after?.payouts[0].state, after?.payouts[0].taken_back.length], ["waiting", 1]);
});

test("the month check has the statement, and what is missing stays open", async () => {
  const january = { from: "2026-01-01", to: "2026-01-31", marketplace: "all" } as const;
  const month = await owner.run((api) => api.getReconciliation(january));
  assert.equal(owner.last.status, 200);
  assert.deepEqual(owner.last.json, month);
  assert.ok(month && month.state !== "matches");
});

test("the fees and refunds are the ones of the analytics", async () => {
  const january = { from: "2026-01-01", to: "2026-01-31", marketplace: "all" } as const;
  const [page, analytics] = [await owner.run((api) => api.getFees(january)), await owner.run((api) => api.getAnalytics(january))];
  assert.ok(page && analytics);
  assert.deepEqual([page.gross_sales, page.held_rows, page.statements], [analytics.figures.gross_sales.amount, 1, 1]);
  assert.equal(sumAmounts(page.groups.map((group) => group.amount)), page.fees);
  assert.deepEqual([page.unusual, page.compared_items], [[], 0]);
});

test("a unit cost is saved, corrected and taken back", async () => {
  const january = { from: "2026-01-01", to: "2026-01-31", marketplace: "all" } as const;
  const [product] = (await owner.run((api) => api.getProducts(january)))?.products ?? [];
  // Without an orders export nobody knows how many pieces were sold, so no result is worked out
  assert.deepEqual([product.listings[0].sku, product.items_without_quantity, product.contribution_after_product_costs], ["CUP", 1, null]);
  const [code] = product.listings;
  const cost = await owner.run((api) => api.saveCost(code, "40.00", "2026-01-01", null, "AED"));
  assert.deepEqual([cost.unit_cost, cost.effective_from], ["40.00", "2026-01-01"]);
  await owner.refused(409, /./, (api) => api.saveCost(code, "41.00", "2026-01-01", null, "AED"));
  await owner.refused(422, /./, (api) => api.saveCost(code, "-1.00", "2026-01-02", null, "AED"));
  const corrected = await owner.run((api) => api.saveCost(code, "41.00", "2026-01-01", cost.id, "AED"));
  const [now] = (await owner.run((api) => api.getProducts(january)))?.products ?? [];
  assert.deepEqual([now.costs.map((one) => one.unit_cost), now.cost_state], [["41.00"], "no_quantity"]);
  await owner.run((api) => api.takeBackCost(corrected.id));
  await owner.refused(404, /./, (api) => api.takeBackCost(UNKNOWN));
  await owner.refused(404, /./, (api) => api.joinCodes(code, { ...code, account_id: UNKNOWN }));
});

test("files that are refused", async () => {
  const { id } = await owner.run((api) => api.startUpload());
  await owner.refused(422, /not an Excel/, (api) => api.addUploadFile(id, new Blob(["%PDF-1.7 invented"]), "xlsx"));
  await owner.refused(422, /empty/, (api) => api.addUploadFile(id, new Blob([]), "csv"));
  await owner.refused(422, /^File type must be one of/, (api) => api.addUploadFile(id, csv(), "xls" as "csv"));
  await owner.refused(404, /not found/, (api) => api.addUploadFile(UNKNOWN, csv(), "csv"));
  const wrong = await owner.raw("POST", `/v1/uploads/${id}/files?file_type=csv`, { a: 1 });
  checkError(wrong, 415, /octet-stream/);
  assert.deepEqual((await owner.run((api) => api.getUpload(id))).files, []);
});

test("20 MB arrives whole over real HTTP, and one byte more is refused", async () => {
  const { id } = await owner.run((api) => api.startUpload());
  const biggest = new Blob([new Uint8Array(20 * 1024 * 1024).fill(97)]);
  const file = await owner.run((api) => api.addUploadFile(id, biggest, "csv"));
  assert.equal(file.size_bytes, biggest.size);
  assert.equal(file.sha256, createHash("sha256").update(new Uint8Array(await biggest.arrayBuffer())).digest("hex"));
  // Several sizes, because a server that answers too early breaks the connection before the reason is read.
  for (const extra of [1, 1024, 5 * 1024 * 1024]) {
    const tooLarge = new Blob([biggest, new Uint8Array(extra).fill(97)]);
    await owner.refused(413, /larger than 20 MB/, (api) => api.addUploadFile(id, tooLarge, "csv"));
  }
  await owner.refused(404, /not found/, (api) => api.addUploadFile(UNKNOWN, biggest, "csv"));
  await owner.run((api) => api.cancelUpload(id));
});

test("a file that the person stops leaves nothing", async () => {
  const { id } = await owner.run((api) => api.startUpload());
  const stop = new AbortController();
  // A real connection that breaks halfway.
  const body = new ReadableStream({
    async pull(controller) {
      controller.enqueue(new Uint8Array(1024).fill(97));
      await new Promise((resolve) => setTimeout(resolve, 20));
    },
  });
  setTimeout(() => stop.abort(), 200);
  await assert.rejects(owner.send(`${API_URL}/v1/uploads/${id}/files?file_type=csv`, {
    method: "POST", body, signal: stop.signal, duplex: "half",
    headers: { "Content-Type": "application/octet-stream", "X-CSRF-Token": (await owner.run((api) => api.me()))!.csrf_token },
  } as RequestInit), /abort/i);
  assert.deepEqual((await owner.run((api) => api.getUpload(id))).files, []);
  await owner.run((api) => api.addUploadFile(id, csv(), "csv"));
  await owner.run((api) => api.cancelUpload(id));
});

test("a viewer reads, and another organization sees nothing", async () => {
  const { id } = await owner.run((api) => api.startUpload());
  const viewer = await join(owner, "viewer");
  assert.equal((await viewer.run((api) => api.getUpload(id))).id, id);
  await viewer.refused(403, /view this but not change/, (api) => api.startUpload());
  await viewer.refused(403, /view this but not change/, (api) => api.addUploadFile(id, csv(), "csv"));
  const stranger = await newOwner("Other Trading");
  for (const call of [
    (api: Browser["api"]) => api.getUpload(id),
    (api: Browser["api"]) => api.addUploadFile(id, csv(), "csv"),
    (api: Browser["api"]) => api.cancelUpload(id),
  ]) await stranger.refused(404, /not found/, call);
  assert.deepEqual((await stranger.run((api) => api.listUploads())).uploads, []);
});

test("both sides know the same states and file types", async () => {
  const { schemas } = (await (await fetch(`${API_URL}/openapi.json`)).json()).components;
  assert.deepEqual(schemas.Upload.properties.state.enum, [...UPLOAD_STATES]);
  assert.deepEqual(schemas.UploadFile.properties.file_type.enum, [...UPLOAD_FILE_TYPES]);
  assert.deepEqual(schemas.FileProblem.properties.code.enum, [...FILE_PROBLEMS]);
  const problems = schemas.ReportFileProblem.properties.code.anyOf.flatMap((part: { enum: string[] }) => part.enum);
  assert.deepEqual(problems, [...FILE_PROBLEMS, ...REPORT_PROBLEMS]);
  assert.deepEqual(schemas.Identification.properties.needs.anyOf[0].enum, [...UPLOAD_NEEDS]);
  assert.deepEqual(schemas.ReportSheet.properties.report_type.anyOf[0].enum, [...REPORT_TYPES]);
  assert.deepEqual(schemas.MarketplaceAccount.properties.marketplace.enum, [...SELLER_MARKETPLACES]);
});

test("a browser may send a file, and only from the app", async () => {
  const ask = (origin: string) => fetch(`${API_URL}/v1/uploads/${UNKNOWN}/files`, {
    method: "OPTIONS",
    headers: {
      Origin: origin, "Access-Control-Request-Method": "POST",
      "Access-Control-Request-Headers": "content-type,x-csrf-token",
    },
  });
  assert.equal((await ask(ORIGIN)).headers.get("access-control-allow-origin"), ORIGIN);
  assert.equal((await ask("https://evil.example")).headers.get("access-control-allow-origin"), null);
});

test("the currency of a saved report is changed once, and its money moves to other pages", async () => {
  const person = await newOwner();
  const account = await person.run((api) => api.addMarketplaceAccount("amazon_ae", "Shop in pounds"));
  const cells = ["S-1", "2026-01-01", "2026-01-14", "2026-01-16", "", "GBP", "Order", "404-1", "ItemPrice", "Principal", "100.00", "2026-01-05",
    "", "CUP", ""].join("\t");
  const { id } = await person.run((api) => api.startUpload());
  await person.run((api) => api.addUploadFile(id, csv(`${SETTLEMENT}\n${cells}`), "csv"));
  await person.run((api) => api.inspectUpload(id));
  const found = await person.run((api) => api.identifyUpload(id, { accountId: account.id }));
  assert.deepEqual([found.needs, found.currency, found.currency_found?.found], [null, "GBP", "clear"]);
  await person.run((api) => api.mapUpload(id));
  await person.run((api) => api.validateUpload(id));
  const { preview_fingerprint: print, currency } = await person.run((api) => api.previewUpload(id));
  assert.equal(currency, "GBP");
  await person.refused(409, /Confirm this currency/, (api) => api.confirmUpload(id, print!, newKey(), {}));
  await person.run((api) => api.confirmUpload(id, print!, newKey(), { currency: "GBP" }));

  const january = { from: "2026-01-01", to: "2026-01-31", marketplace: "all" } as const;
  const payout = async (code?: string) => {
    const page = await person.run((api) => api.getAnalytics({ ...january, currency: code }));
    return [page?.currency, page?.figures.net_payout.amount];
  };
  assert.deepEqual(await payout(), ["GBP", "100.00"], "the pages open in what was saved last");
  await person.refused(409, /changed this currency meanwhile/, (api) => api.changeCurrency(id, "EUR", "USD"));
  assert.equal(checkWire(await person.run((api) => api.changeCurrency(id, "EUR", "GBP"))).currency, "EUR");
  await person.run((api) => api.changeCurrency(id, "EUR", "GBP")); // a retry changes nothing
  assert.deepEqual([await payout("EUR"), await payout("GBP")], [["EUR", "100.00"], ["GBP", "0.00"]]);
  assert.deepEqual(await person.run((api) => api.getCurrencies()), {
    current: "EUR", saved: [{ currency: "EUR", reports: 1, expenses: 0 }],
  });
});

test("a saved report is reset, and the history of one account is cleared", async () => {
  const person = await newOwner();
  const account = await person.run((api) => api.addMarketplaceAccount("amazon_ae", "Start over"));
  const cells = ["S-1", "2026-01-01", "2026-01-14", "2026-01-16", "", "AED", "Order", "404-1", "ItemPrice", "Principal", "100.00", "2026-01-05",
    "", "CUP", ""].join("\t");
  const january = { from: "2026-01-01", to: "2026-01-31", marketplace: "all" } as const;
  const payout = async () => (await person.run((api) => api.getAnalytics(january)))?.figures.net_payout.amount;
  const save = async (isDraft = false) => {
    const { id } = await person.run((api) => api.startUpload());
    await person.run((api) => api.addUploadFile(id, csv(`${SETTLEMENT}\n${cells}`), "csv"));
    await person.run((api) => api.inspectUpload(id));
    await person.run((api) => api.identifyUpload(id, { accountId: account.id }));
    if (isDraft) return id;
    await person.run((api) => api.mapUpload(id));
    await person.run((api) => api.validateUpload(id));
    const { preview_fingerprint: print } = await person.run((api) => api.previewUpload(id));
    await person.run((api) => api.confirmUpload(id, print!, newKey(), { currency: "AED" }));
    return id;
  };
  const first = await save();
  assert.equal(await payout(), "100.00");
  assert.equal((await person.run((api) => api.getUpload(first))).marketplace_account_id, account.id);
  await person.refused(409, /changed meanwhile/, (api) => api.resetUpload(first, false));
  assert.equal(checkWire(await person.run((api) => api.resetUpload(first, true))).state, "reset");
  assert.equal(await payout(), "0.00");
  await save();
  assert.equal(await payout(), "100.00", "saved again, and counted once");

  const draft = await save(true);
  assert.equal((await person.run((api) => api.resetUpload(draft, false))).state, "inspected");

  const found = await person.run((api) => api.savedHistory(account.id));
  assert.deepEqual(found, { marketplace_account_id: account.id, uploads: 2, saved_reports: 1, decisions: 0, confirmed_payouts: 0 });
  await person.refused(409, /Nothing was deleted/, (api) => api.clearHistory(account.id, 1));
  assert.deepEqual(await person.run((api) => api.clearHistory(account.id, 2)), found);
  assert.equal(await payout(), "0.00");
  assert.deepEqual((await person.run((api) => api.listUploads())).uploads.map(({ id }) => id), [draft]);
  assert.equal((await person.run((api) => api.savedHistory(null))).uploads, 0);
});
