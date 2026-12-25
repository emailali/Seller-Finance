"""Opens good and hostile files in the real locked-down process. All content is invented."""

import csv
import io
import os
import struct
import subprocess
import sys
import tempfile
import time
import zipfile
import zlib

import pytest
from app import inspect_worker, inspection
from app.inspection import Findings, InspectionUnavailable, inspect_file

linux_only = pytest.mark.skipif(sys.platform != "linux", reason="The limits exist only on Linux")


def look(content: bytes, file_type: str, seconds: float = 30) -> Findings:
    with tempfile.TemporaryFile() as file:
        file.write(content)
        return inspect_file(file_type, file, seconds, allow_no_limits=False)


def csv_file(content: str | bytes) -> Findings:
    return look(content.encode() if isinstance(content, str) else content, "csv")


OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RELATIONS = "http://schemas.openxmlformats.org/package/2006/relationships"
TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
SHEET = """<row r="1"><c r="A1" t="s"><v>1</v></c><c r="C1" t="inlineStr"><is><t>Amount</t></is></c></row>
           <row r="2"><c r="A2" t="s"><v>0</v></c><c r="C2"><v>10.5</v></c></row>"""
SHARED = "<si><t>A-1</t></si><si><r><t>Order </t></r><r><t>ref</t></r><rPh><t>no</t></rPh></si>"


def parts(sheets: dict[str, str] | None = None, shared: str = SHARED) -> dict[str, str | bytes]:
    sheets = sheets or {"Payments": SHEET}
    listed = "".join(f'<sheet name="{name}" sheetId="{i}" r:id="r{i}"/>' for i, name in enumerate(sheets, 1))
    links = "".join(
        f'<Relationship Id="r{i}" Type="{OFFICE}/worksheet" Target="worksheets/sheet{i}.xml"/>'
        for i in range(1, len(sheets) + 1)
    )
    return {
        "[Content_Types].xml": f'<Types xmlns="{TYPES}">'
        '<Default Extension="xml" ContentType="application/xml"/></Types>',
        "_rels/.rels": f'<Relationships xmlns="{RELATIONS}">'
        f'<Relationship Id="x" Type="{OFFICE}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<workbook xmlns="{MAIN}" xmlns:r="{OFFICE}"><sheets>{listed}</sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{RELATIONS}">{links}'
        f'<Relationship Id="s" Type="{OFFICE}/sharedStrings" Target="/xl/sharedStrings.xml"/></Relationships>',
        "xl/sharedStrings.xml": f'<sst xmlns="{MAIN}">{shared}</sst>',
    } | {
        f"xl/worksheets/sheet{i}.xml": f'<worksheet xmlns="{MAIN}"><sheetData>{rows}</sheetData></worksheet>'
        for i, rows in enumerate(sheets.values(), 1)
    }


def pack(files: dict[str, str | bytes], method: int = zipfile.ZIP_DEFLATED) -> bytes:
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", method) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return packed.getvalue()


def excel(**changes) -> Findings:
    return look(pack(parts(**changes)), "xlsx")


# Good files


@pytest.mark.parametrize(
    ("content", "encoding", "delimiter"),
    [
        (b"ref,amount\nA-1,10.00\n", "utf-8", ","),
        ("ref,amount\nA-1,10.00\n".encode("utf-8-sig"), "utf-8", ","),
        (b"ref;amount\r\nA-1;10,00\r\n", "utf-8", ";"),
        ('ref\tamount\nA-1\t"1,250.50"\n'.encode("utf-16"), "utf-16", "\t"),
        (b"ref|amount\nA-1|10", "utf-8", "|"),
    ],
)
def test_csv_dialects(content, encoding, delimiter):
    found = csv_file(content)
    assert (found.problem, found.encoding, found.delimiter) == (None, encoding, delimiter)
    [sheet] = found.sheets
    assert (sheet.name, sheet.rows, sheet.columns, sheet.headers) == (None, 2, 2, ["ref", "amount"])


def test_the_header_is_found_below_the_lines_about_the_report():
    rows = (
        'Report for September\n\n"All amounts in AED, unless stated"\n'
        "رقم الطلب,Amount,Type\n1,2.00,Order\n,,\n3,4.00,\n"
    )
    [sheet] = csv_file(rows).sheets
    assert (sheet.header_row, sheet.headers) == (4, ["رقم الطلب", "Amount", "Type"])
    assert sheet.rows == 5, "empty rows do not count"


@pytest.mark.parametrize(
    ("content", "delimiter"),
    [
        ('"Total, all fees";1,50\n"Refund, partial";2,75\nplain;3\n', ";"),
        ("Shop, Dubai, UAE, report\nref\tnote\nA\tone, two\nB\tthree\nC\tfour\n", "\t"),
        ("ref,note\nA,x;y;z\nB,x\n", ","),
    ],
)
def test_signs_inside_the_cells_do_not_confuse_the_delimiter(content, delimiter):
    assert csv_file(content).delimiter == delimiter


def test_an_excel_file():
    found = excel()
    assert found.problem is None
    [sheet] = found.sheets
    assert (sheet.name, sheet.rows, sheet.columns, sheet.header_row) == ("Payments", 2, 3, 1)
    assert sheet.headers == ["Order ref", "", "Amount"]
    assert (sheet.is_hidden, sheet.formula_cells) == (False, 0)


def test_hidden_sheets_and_formulas_are_reported_and_formulas_never_run():
    files = parts({"Shown": SHEET, "Kept": '<row r="1"><c r="A1"><f>1/0</f><v>7</v></c></row>'})
    files["xl/workbook.xml"] = files["xl/workbook.xml"].replace('name="Kept"', 'name="Kept" state="veryHidden"')
    shown, kept = look(pack(files), "xlsx").sheets
    assert (shown.is_hidden, kept.is_hidden) == (False, True)
    assert (kept.formula_cells, kept.headers) == (1, ["7"])


def test_a_link_in_a_cell_is_fine_and_is_not_followed():
    files = parts()
    files["xl/worksheets/_rels/sheet1.xml.rels"] = (
        f'<Relationships xmlns="{RELATIONS}"><Relationship Id="h" Type="{OFFICE}/hyperlink" '
        'Target="http://127.0.0.1:9/" TargetMode="External"/></Relationships>'
    )
    assert look(pack(files), "xlsx").problem is None


# Odd files that are read all the same


@pytest.mark.parametrize(
    ("content", "notes"),
    [
        ("name,city\nزيد,دبي\n".encode("cp1256"), ["letters_lost"]),
        ('a,b\n"1"x,2\n', ["broken_rows"]),
        ('a,b\n1,"never closed\n3,4\n', ["broken_rows"]),
        ('a,b,c,d\n1,"x,3,4\n1,2,3,4\n1,",3,4\n', ["broken_rows"]),  # both quotes fit, and would swallow a row
        ('a,b\n1,"two\nlines"\n', []),
    ],
)
def test_an_odd_csv_file_has_a_note(content, notes):
    found = csv_file(content)
    assert (found.problem, found.notes) == (None, notes)


@pytest.mark.parametrize("encoding", ["utf-16-le", "utf-16-be"])
def test_utf_16_without_its_mark(encoding):
    found = csv_file("order_ref,amount\nA-1,10.00\n".encode(encoding))
    assert (found.problem, found.encoding, found.sheets[0].headers) == (None, "utf-16", ["order_ref", "amount"])


@pytest.mark.parametrize(
    ("name", "note"),
    [
        ("xl/externalLinks/externalLink1.xml", "outside_links"),
        ("xl/connections.xml", "outside_links"),
        ("xl/embeddings/oleObject1.bin", "files_inside"),
        ("inner.zip", "files_inside"),
    ],
)
def test_what_an_excel_file_points_to_or_holds_is_never_opened(name, note):
    found = look(extra(name), "xlsx")
    assert (found.problem, found.notes, found.sheets[0].rows) == (None, [note], 2)


def test_a_workbook_with_another_kind_of_sheet():
    files = parts({"Data": SHEET, "Dialog": SHEET})
    links = files["xl/_rels/workbook.xml.rels"]
    files["xl/_rels/workbook.xml.rels"] = links.replace(
        'worksheet" Target="worksheets/sheet2', 'dialogsheet" Target="worksheets/sheet2'
    )
    found = look(pack(files), "xlsx")
    assert (found.problem, [sheet.name for sheet in found.sheets]) == (None, ["Data"])
    files["xl/_rels/workbook.xml.rels"] = files["xl/_rels/workbook.xml.rels"].replace("dialogsheet", "xlMacrosheet")
    assert look(pack(files), "xlsx").problem == "has_macros"


# Refused files


def test_every_problem_has_a_sentence_and_the_worker_uses_no_other():
    import re

    used = set(re.findall(r'(?:Refused\(|"problem": )"(\w+)"', open(inspect_worker.__file__).read()))
    used |= {"cell_too_long", "broken_file"}
    assert used <= set(inspection.PROBLEMS)
    assert set(inspection.PROBLEMS) - used == {"too_slow"}, "that one is set by the caller"


@pytest.mark.parametrize(
    ("content", "problem"),
    [
        (b"a,b\n1,\0", "not_text"),
        ("just one column\n1\n2\n", "no_table"),
        ("\n\n ,\t, \n", "no_table"),
        ("a,b\n1," + "x" * 32_768, "cell_too_long"),
        (",".join(["x"] * 201), "too_many_columns"),
        ("a,b\n" * 500_001, "too_many_rows"),
        ("x," * 9_000_000, "too_complex"),
    ],
)
def test_refused_csv_files(content, problem):
    assert csv_file(content).problem == problem


def test_the_largest_csv_that_is_allowed():
    [sheet] = csv_file(",".join(["x" * 32_767] * 2) + "\n" + ",".join(["x"] * 200) + "\n" + "a,b\n" * 499_998).sheets
    assert (sheet.rows, sheet.columns) == (500_000, 200)


def extra(name: str, content: str | bytes = "x") -> bytes:
    return pack(parts() | {name: content})


def content_type(kind: str) -> bytes:
    files = parts()
    files["[Content_Types].xml"] = (
        f'<Types xmlns="{TYPES}"><Override PartName="/xl/workbook.xml" ContentType="{kind}"/></Types>'
    )
    return pack(files)


def encrypted() -> bytes:
    packed = bytearray(pack(parts()))
    start = packed.find(b"PK\x01\x02")
    packed[start + 8] |= 1
    return bytes(packed)


def with_doctype(declaration: str, text: str = "&x;") -> bytes:
    files = parts(shared=SHARED + f"<si><t>{text}</t></si>")
    files["xl/sharedStrings.xml"] = declaration + files["xl/sharedStrings.xml"]
    return pack(files)


def twice() -> bytes:
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        for name, content in parts().items():
            archive.writestr(name, content)
        archive.writestr("XL/Workbook.xml", "another one")
    return packed.getvalue()


def many_rows() -> bytes:
    rows = "".join(f"<row><c><v>{i * 7919 % 99_991}</v></c><c><v>{i}</v></c></row>" for i in range(500_001))
    return pack(parts({"S": rows}))


LAUGHS = '<!DOCTYPE a [<!ENTITY y "haha"><!ENTITY x "&y;&y;&y;&y;">]>'
OUTSIDE = '<!DOCTYPE a [<!ENTITY x SYSTEM "file:///etc/passwd">]>'


@pytest.mark.parametrize(
    ("make", "problem"),
    [
        (lambda: extra("xl/vbaProject.bin"), "has_macros"),
        (lambda: extra("xl/macrosheets/sheet1.xml"), "has_macros"),
        (lambda: extra("xl/activeX/activeX1.xml"), "has_macros"),
        (lambda: content_type("application/vnd.ms-excel.sheet.macroEnabled.main+xml"), "has_macros"),
        (lambda: extra("../../etc/cron.d/x"), "unsafe_path"),
        (lambda: extra("/etc/passwd"), "unsafe_path"),
        (lambda: extra("xl\\..\\x"), "unsafe_path"),
        (encrypted, "has_password"),
        (lambda: pack(parts() | {f"x{i}": "" for i in range(995)}), "too_many_parts"),
        (lambda: with_doctype(LAUGHS), "broken_file"),
        (lambda: with_doctype(OUTSIDE), "broken_file"),
        (lambda: with_doctype("<!DOCTYPE a>", "x"), "broken_file"),
        (lambda: pack(parts(), zipfile.ZIP_LZMA), "broken_file"),
        (twice, "broken_file"),
        (lambda: pack({"a.txt": "x"}), "broken_file"),
        (lambda: b"PK\x03\x04" + b"\0" * 200, "broken_file"),
        (lambda: pack(parts())[:-30], "broken_file"),
        (lambda: pack(parts(shared="<si><t>one</t></si>")), "broken_file"),
        (lambda: pack(parts({f"S{i}": SHEET for i in range(21)})), "too_many_sheets"),
        (lambda: pack(parts({"S": '<row><c r="GS1"><v>1</v></c></row>'})), "too_many_columns"),
        (many_rows, "too_many_rows"),
        (lambda: pack(parts({"S": '<row><c r="A"><v>1</v></c></row>'})), "broken_file"),
        (lambda: pack(parts({"S": '<row r="-1"><c><v>1</v></c></row>'})), "broken_file"),
        (lambda: pack(parts({"S": '<row><c t="s"><v>-1</v></c></row>'})), "broken_file"),
        (lambda: pack(parts({"S": f'<row><c t="str"><v>{"x" * 32_768}</v></c></row>'})), "cell_too_long"),
        (lambda: pack(parts({"S": "<row><c><v>1</v></c></row>"})), "no_table"),
        (lambda: pack(parts({"S": "<row><c>"})), "broken_file"),
    ],
)
def test_refused_excel_files(make, problem):
    assert look(make(), "xlsx").problem == problem


def test_a_damaged_part():
    packed = bytearray(pack(parts(), zipfile.ZIP_STORED))
    packed[packed.find(b"<worksheet") + 5] ^= 1
    assert look(bytes(packed), "xlsx").problem == "broken_file"


# ZIP bombs


def bomb(size: int, stated: int | None = None) -> bytes:
    """A sheet of `size` spaces. `stated` is the size that the file claims to have."""
    files = parts()
    files["xl/worksheets/sheet1.xml"] = f'<worksheet xmlns="{MAIN}">'.encode() + b" " * size + b"</worksheet>"
    packed = pack(files)
    if stated is not None:
        real = struct.pack("<I", len(files["xl/worksheets/sheet1.xml"]))
        packed = packed.replace(real, struct.pack("<I", stated))
    return packed


def test_a_zip_bomb_is_stopped_early():
    packed = bomb(400 * 1024 * 1024)
    assert len(packed) < 1024 * 1024
    started = time.monotonic()
    assert look(packed, "xlsx").problem == "expands_too_much"
    assert time.monotonic() - started < 5


def test_a_smaller_bomb_is_stopped_by_its_ratio():
    assert look(bomb(50 * 1024 * 1024), "xlsx").problem == "expands_too_much"


def test_a_bomb_that_lies_about_its_size():
    assert look(bomb(50 * 1024 * 1024, stated=1000), "xlsx").problem in ("expands_too_much", "broken_file")


def test_the_total_counts_and_not_only_each_part():
    """Every sheet stays under 100 to 1, and all of them together are over 200 MB."""
    noise = zlib.compress(os.urandom(300_000), 0).hex()[:600_000]
    filler = f"<!--{noise}-->" + " " * 22_000_000
    found = excel(sheets={f"S{i}": SHEET + filler for i in range(10)})
    assert found.problem == "expands_too_much"


# The process itself


@linux_only
def test_the_worker_has_no_rights_left():
    """Runs code inside the same limits, as if a file had taken over the process."""
    code = f"""
import ctypes, os, signal, socket, sys, threading
sys.path.insert(0, {os.path.dirname(inspect_worker.__file__)!r})
import inspect_worker as worker
worker._limit_resources(); worker._limit_system_calls()
attempts = dict(
    read_a_file=lambda: open("/etc/passwd"),
    read_the_secrets_of_the_api=lambda: open(f"/proc/{{os.getppid()}}/environ"),
    write_a_file=lambda: open("/tmp/x", "w"),
    list_a_folder=lambda: os.listdir("/"),
    delete=lambda: os.unlink("/tmp/x"),
    open_a_socket=lambda: socket.socket(),
    start_a_program=lambda: os.execv("/bin/sh", ["sh"]),
    fork=lambda: os.fork(),
    start_a_thread=lambda: threading.Thread(target=print).start(),
    signal_the_api=lambda: os.kill(1, signal.SIGTERM),
    raise_its_own_limits=lambda: __import__("resource").setrlimit(9, (2**40, 2**40)),
    take_memory=lambda: bytearray(300 * 1024 * 1024),
)
for name, attempt in attempts.items():
    try:
        attempt()
        os.write(1, f"{{name}} WORKED\\n".encode())
    except (OSError, RuntimeError, MemoryError, ValueError, ImportError):
        os.write(1, f"{{name}} refused\\n".encode())
"""
    ran = subprocess.run([sys.executable, "-I", "-S", "-c", code], capture_output=True, text=True, timeout=20)
    lines = ran.stdout.splitlines()
    assert len(lines) == 12, ran.stderr
    assert [line for line in lines if not line.endswith("refused")] == []


@linux_only
def test_the_real_worker_locks_itself_before_it_reads():
    command = [sys.executable, "-I", "-S", "-B", str(inspection.WORKER), "csv"]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env={}) as worker:
        assert worker.stdout.readline() == b"ready\n"  # and now it waits for a file that does not come
        facts = {name: open(f"/proc/{worker.pid}/{name}").read() for name in ("status", "limits")}
        worker.kill()
    assert "Seccomp:\t2" in facts["status"]
    assert "NoNewPrivs:\t1" in facts["status"]
    assert str(inspect_worker.MAX_MEMORY) in facts["limits"]


def test_an_error_text_does_not_reach_the_log_of_the_api(monkeypatch, tmp_path, capfd):
    worker_that(monkeypatch, tmp_path, "print('ready', flush=True)\nraise ValueError('Fatima Example')")
    csv_file("a,b")
    assert "Fatima" not in "".join(capfd.readouterr())


@linux_only
def test_the_worker_gets_no_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("SESSION_SECRET", "do-not-pass-on")
    probe = tmp_path / "probe.py"
    probe.write_text("import os\nprint('ready')\nraise SystemExit(len(os.environ.keys() - {'LC_CTYPE'}))")
    monkeypatch.setattr(inspection, "WORKER", probe)
    codes = []
    monkeypatch.setattr(inspection.logger, "warning", lambda _, code: codes.append(code))
    csv_file("a,b")
    assert codes == []


def worker_that(monkeypatch, tmp_path, code: str) -> None:
    script = tmp_path / "worker.py"
    script.write_text(code)
    monkeypatch.setattr(inspection, "WORKER", script)


@pytest.mark.parametrize("code", ["raise SystemExit(1)", "print('hello')", "import nothing_like_this"])
def test_a_fault_on_our_side_is_not_blamed_on_the_file(monkeypatch, tmp_path, code):
    worker_that(monkeypatch, tmp_path, code)
    with pytest.raises(InspectionUnavailable):
        csv_file("a,b")


@pytest.mark.parametrize(
    "answer",
    [
        "",
        "not json",
        "[]",
        '{"problem": "something new"}',
        '{"problem": null, "sheets": [{"name": null}]}',
        '{"problem": null, "sheets": ' + str([{}] * 21).replace("'", '"') + "}",
    ],
)
def test_the_answer_of_the_worker_is_checked(monkeypatch, tmp_path, answer):
    worker_that(monkeypatch, tmp_path, f"print('ready')\nprint({answer!r})")
    assert csv_file("a,b").problem == "broken_file"


def test_a_crash_or_a_hang_after_the_start_is_the_fault_of_the_file(monkeypatch, tmp_path):
    worker_that(monkeypatch, tmp_path, "import os\nprint('ready', flush=True)\nos.abort()")
    assert csv_file("a,b").problem == "broken_file"
    worker_that(monkeypatch, tmp_path, "import time\nprint('ready', flush=True)\ntime.sleep(60)")
    started = time.monotonic()
    assert look(b"a,b", "csv", seconds=0.5).problem == "too_slow"
    assert time.monotonic() - started < 3


@linux_only
def test_linux_always_has_the_limits(monkeypatch):
    seen = []
    real = subprocess.Popen
    monkeypatch.setattr(
        inspection.subprocess, "Popen", lambda command, **rest: seen.append(command) or real(command, **rest)
    )
    with tempfile.TemporaryFile() as file:
        file.write(b"a,b")
        inspect_file("csv", file, allow_no_limits=True)
    assert "--without-limits" not in seen[0]


def test_nothing_from_the_file_reaches_the_log(caplog):
    caplog.set_level(0)
    csv_file('buyer,phone\n"Fatima Example"x,0501234567\n')
    excel(sheets={"Fatima Example": "<row><c>"})
    assert "Fatima" not in caplog.text


@pytest.mark.parametrize(
    ("text", "row"),
    [
        ('a,b,c,d\n"1,2,3,4"\n', ["1", "2", "3", "4"]),
        ('a,b,c,d\n"1,""2, two"",3,4"\n', ["1", "2, two", "3", "4"]),
        ('a,b,c,d\n"1,2,3"\n', ["1,2,3"]),  # one column short, so it could be a sentence
        ('a,b,c\n"1,2,3"\n', ["1,2,3"]),
        ('a,b,c,d\n"1,2,3,4",,,\n', ["1,2,3,4", "", "", ""]),
    ],
)
def test_a_row_that_is_wholly_in_quotes_is_opened_only_if_it_fits(text, row):
    read = inspect_worker._unwrapped(csv.reader(io.StringIO(text)), ",")
    assert list(read)[1] == row
