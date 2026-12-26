"""Takes personal and seller data out of what someone types in an issue report.

The drawer does the same before sending (frontend/lib/redaction.ts), so the person sees what we receive. This is the one
that counts. Both follow tests/fixtures/redaction.json.
"""

import re

_D = "[0-9\u0660-\u0669]"
_LINK = re.compile(r"(?:https?://|www\.)\S+", re.I)
_EMAIL = re.compile(r"[^\s@<>()\",;:]+@[A-Za-z0-9.-]*[A-Za-z0-9]")
_ACCOUNT = re.compile(r"\b[A-Z]{2}[0-9]{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b")
# Dates and amounts with two decimals stay. Any other run of 7 or more digits goes: a phone, an order, a tax number.
_NUMBER = re.compile(
    rf"(20{_D}{{2}}-[01]{_D}-[0-3]{_D}(?!{_D})|{_D}{{1,9}}\.{_D}{{2}}(?![-.]?{_D}))|\+?{_D}(?:[ ().-]{{0,2}}{_D}){{6,}}"
)
_CELL = re.compile(rf"\S*{_D}\S*")
_ROW = "[table row removed]"


def _is_table_row(line: str) -> bool:
    if line.count("\t") >= 2:
        return True
    for mark in ",;|":
        cells = [cell.strip(" \"'") for cell in line.split(mark)]
        if len(cells) >= 4 and sum(bool(_CELL.fullmatch(cell)) for cell in cells) >= 2:
            return True
    return False


def redact(text: str) -> str:
    lines: list[str] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not _is_table_row(line):
            lines.append(line)
        elif not lines or lines[-1] != _ROW:
            lines.append(_ROW)
    text = "\n".join(lines)
    text = _LINK.sub("[link removed]", text)
    text = _EMAIL.sub("[email removed]", text)
    text = _ACCOUNT.sub("[account number removed]", text)
    return _NUMBER.sub(lambda match: match[1] or "[number removed]", text)
