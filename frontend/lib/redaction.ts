/**
 * Takes personal and seller data out of what someone types in an issue report, before it leaves the browser. The server
 * does the same again (backend/app/redaction.py). Both follow tests/fixtures/redaction.json.
 */
const D = "[0-9\\u0660-\\u0669]";
const LINK = /(?:https?:\/\/|www\.)\S+/gi;
const EMAIL = /[^\s@<>()",;:]+@[A-Za-z0-9.-]*[A-Za-z0-9]/g;
const ACCOUNT = /\b[A-Z]{2}[0-9]{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b/g;
// Dates and amounts with two decimals stay. Any other run of 7 or more digits goes: a phone, an order, a tax number.
const NUMBER = new RegExp(
  `(20${D}{2}-[01]${D}-[0-3]${D}(?!${D})|${D}{1,9}\\.${D}{2}(?![-.]?${D}))|\\+?${D}(?:[ ().-]{0,2}${D}){6,}`, "g",
);
const CELL = new RegExp(`^\\S*${D}\\S*$`);
const ROW = "[table row removed]";

function isTableRow(line: string): boolean {
  if (line.split("\t").length > 2) return true;
  return [",", ";", "|"].some((mark) => {
    const cells = line.split(mark).map((cell) => cell.replace(/^[ "']+|[ "']+$/g, ""));
    return cells.length >= 4 && cells.filter((cell) => CELL.test(cell)).length >= 2;
  });
}

export function redact(text: string): string {
  const lines: string[] = [];
  for (const line of text.replace(/\r\n?/g, "\n").split("\n")) {
    if (!isTableRow(line)) lines.push(line);
    else if (lines.at(-1) !== ROW) lines.push(ROW);
  }
  return lines.join("\n")
    .replace(LINK, "[link removed]")
    .replace(EMAIL, "[email removed]")
    .replace(ACCOUNT, "[account number removed]")
    .replace(NUMBER, (_, kept: string | undefined) => kept ?? "[number removed]");
}
