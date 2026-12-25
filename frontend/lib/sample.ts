import report from "./sample-report.json";

/** What the app says about public/sample-amazon-settlement.csv. A backend test fails if the two differ. */
export type SampleReport = typeof report;
export const SAMPLE: SampleReport = report;
export const SAMPLE_FILE = "/sample-amazon-settlement.csv";

export interface SampleRow {
  /** Counted as in a spreadsheet, so the names of the columns are row 1. */
  number: number;
  kind: string;
  label: string;
  product: string;
  amount: string;
}

/** The invented file has no quotes and no commas inside a cell, so a split is enough. */
export function sampleRows(csv: string): SampleRow[] {
  const [head, ...lines] = csv.trim().split(/\r?\n/);
  const names = head.split(",");
  return lines.map((line, index) => {
    const cells = line.split(",");
    const cell = (name: string) => cells[names.indexOf(name)] ?? "";
    const isHeading = cell("total-amount") !== "";
    return {
      number: index + 2,
      kind: isHeading ? "Statement" : cell("transaction-type"),
      label: isHeading ? "Paid on 16 Dec" : cell("amount-description"),
      product: cell("sku"),
      amount: isHeading ? cell("total-amount") : cell("amount"),
    };
  });
}
