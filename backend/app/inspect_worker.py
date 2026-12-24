"""Opens one uploaded file in a process of its own. Run by inspection.py. The API imports the limits only.

The file is hostile until proven otherwise, so this process gives up its rights before it reads the first byte: no
network, no files, no other programs, and little memory and time. It gets no environment, so it never holds a secret. It
uses the standard library only, and what it prints is checked again by the caller.

Input: the file as stdin, and its type as the first argument. Output: the line "ready" once the rights are gone,
then one line of JSON. If "ready" is missing, the fault is on this side and not in the file.

With --rows and a list of columns, it prints those columns of every row instead: one line for each row, and a last line
that says how many there were. All other columns stay in this process.
"""

import codecs
import csv
import ctypes
import io
import itertools
import json
import os
import platform
import posixpath
import re
import struct
import sys
import zipfile
import zlib
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from typing import Any, BinaryIO, NoReturn
from xml.parsers import expat

MAX_SECONDS = 60
MAX_MEMORY = 256 * 1024 * 1024
MAX_OUTPUT = 4 * 1024 * 1024
MAX_ROWS_OUTPUT = 64 * 1024 * 1024

MAX_UNCOMPRESSED = 200 * 1024 * 1024
MAX_RATIO = 100
RATIO_FLOOR = 1024 * 1024  # a part this small does no harm, and short XML compresses very well
MAX_ENTRIES = 1000
MAX_SHEETS = 20
MAX_ROWS = 500_000
MAX_COLUMNS = 200
MAX_CELL = 32_767

HEADER_ROWS = 50  # how far down the header may start
SHOWN_CHARACTERS = 100
_CHUNK = 64 * 1024


class Refused(Exception):
    """The file is not accepted. The code is one of PROBLEMS in inspection.py."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# Giving up rights


def _limit_resources(output: int = MAX_OUTPUT) -> None:
    import resource

    os.nice(10)  # the API goes first

    for kind, limit in (
        (resource.RLIMIT_AS, MAX_MEMORY),
        (resource.RLIMIT_CPU, MAX_SECONDS),
        (resource.RLIMIT_FSIZE, output),
        (resource.RLIMIT_CORE, 0),
    ):
        resource.setrlimit(kind, (limit, limit))


# The system calls that are left. All others fail, which includes opening files, sockets, new processes and signals.
#   read write close fstat lseek mmap mprotect munmap brk rt_sigaction rt_sigprocmask rt_sigreturn pread64 readv writev
#   sched_yield mremap madvise gettimeofday sigaltstack futex clock_gettime exit exit_group getrandom rseq
_ALLOWED = {
    "x86_64": (
        0xC000003E,
        (0, 1, 3, 5, 8, 9, 10, 11, 12, 13, 14, 15, 17, 19, 20, 24, 25, 28, 96, 131, 202, 228, 60, 231, 318, 334),
    ),
    "aarch64": (
        0xC00000B7,
        # The same calls in the same order. This processor has other numbers.
        (63, 64, 57, 80, 62, 222, 226, 215, 214, 134, 135, 139, 67, 65, 66)
        + (124, 216, 233, 169, 132, 98, 113, 93, 94, 278, 293),  # noqa: RUF005
    ),
}


def _limit_system_calls() -> None:
    architecture, numbers = _ALLOWED[platform.machine()]

    def step(code: int, value: int, if_true: int = 0, if_false: int = 0) -> bytes:
        return struct.pack("HBBI", code, if_true, if_false, value)

    load, equal, answer = 0x20, 0x15, 0x06
    allow, refuse, kill = 0x7FFF0000, 0x00050001, 0x80000000  # refuse answers "operation not permitted"
    steps = [step(load, 4), step(equal, architecture, 1, 0), step(answer, kill), step(load, 0)]
    steps += [step(equal, number, len(numbers) - position, 0) for position, number in enumerate(numbers)]
    steps += [step(answer, refuse), step(answer, allow)]

    class Program(ctypes.Structure):
        _fields_ = (("length", ctypes.c_ushort), ("steps", ctypes.c_char_p))

    program = Program(len(steps), b"".join(steps))
    prctl = ctypes.CDLL(None, use_errno=True).prctl
    prctl.argtypes = (ctypes.c_int, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong)
    no_new_privileges, set_filter, filter_mode = 38, 22, 2
    if prctl(no_new_privileges, 1, None, 0, 0) or prctl(set_filter, filter_mode, ctypes.byref(program), 0, 0):
        raise OSError(ctypes.get_errno(), "The system calls could not be limited")


# What both kinds of file share


class Table:
    """Counts the rows of one sheet and keeps the first ones, to find the header."""

    def __init__(self) -> None:
        self.rows = 0
        self.columns = 0
        self.first: list[tuple[int, dict[int, Any]]] = []

    def add(self, number: int, cells: dict[int, Any]) -> None:
        """`cells` holds the filled cells only, by position from 1."""
        if not cells:
            return
        self.rows += 1
        if self.rows > MAX_ROWS:
            raise Refused("too_many_rows")
        self.columns = max(self.columns, max(cells))
        if self.columns > MAX_COLUMNS:
            raise Refused("too_many_columns")
        if len(self.first) < HEADER_ROWS:
            self.first.append((number, cells))

    def header(self) -> tuple[int, dict[int, Any]]:
        """The first of the fullest rows. Reports often start with a few lines about the report itself."""
        return max(self.first, key=lambda row: len(row[1]), default=(0, {}))


def _describe(
    name: str | None, table: Table, header: dict[int, str], *, hidden: bool = False, formulas: int = 0
) -> dict[str, Any]:
    number, _ = table.header()
    return {
        "name": name,
        "is_hidden": hidden,
        "rows": table.rows,
        "columns": table.columns,
        "header_row": number or None,
        "headers": [header.get(i, "")[:SHOWN_CHARACTERS] for i in range(1, max(header, default=0) + 1)],
        "formula_cells": formulas,
    }


def _require_a_table(sheets: list[dict[str, Any]]) -> None:
    if not any(sheet["columns"] >= 2 for sheet in sheets):
        raise Refused("no_table")


# CSV


def _encoding(start: bytes) -> str:
    if start.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16"
    return "utf-8-sig" if start.startswith(codecs.BOM_UTF8) else "utf-8"


def _lines(text: io.TextIOWrapper) -> Iterator[str]:
    for line in text:
        if "\0" in line:
            raise Refused("not_text")
        yield line


def _filled(row: list[str]) -> dict[int, str]:
    return {position: cell for position, cell in enumerate(row, start=1) if cell and not cell.isspace()}


def _delimiter(sample: str) -> str:
    """The one that gives the most rows the same number of columns. A comma in an amount does so only by chance."""

    def score(delimiter: str) -> int:
        widths: Counter[int] = Counter()
        try:
            for row in itertools.islice(csv.reader(io.StringIO(sample, newline=""), delimiter=delimiter), HEADER_ROWS):
                widths[len(row)] += 1
        except csv.Error:  # a field that is too long, often because this is the wrong delimiter
            pass
        return max((rows * (width - 1) for width, rows in widths.items()), default=0)

    return max(",;\t|", key=score)


def _unwrapped(rows: Iterator[list[str]], delimiter: str) -> Iterator[list[str]]:
    """Some programs put a whole row in quotes, which makes it one cell. It is opened only if that gives exactly as many
    columns as the table has. A sentence with commas is left alone."""
    width = 0
    for row in rows:
        if len(row) == 1 and width >= 4 and delimiter in row[0]:
            inner = next(csv.reader([row[0]], delimiter=delimiter), [])
            if len(inner) == width:
                row = inner
        width = max(width, len(row))
        yield row


@contextmanager
def _csv_rows(file: BinaryIO) -> Iterator[tuple[str, str, Iterator[tuple[int, dict[int, str]]]]]:
    """The encoding, the delimiter, and the number and filled cells of each row."""
    csv.field_size_limit(MAX_CELL)
    encoding = _encoding(file.read(4))
    file.seek(0)
    text = io.TextIOWrapper(file, encoding=encoding, errors="strict", newline="")
    try:
        delimiter = _delimiter(text.read(_CHUNK))
        text.seek(0)
        rows = enumerate(_unwrapped(csv.reader(_lines(text), delimiter=delimiter, strict=True), delimiter), start=1)
        yield encoding, delimiter, ((number, _filled(row)) for number, row in rows)
    except UnicodeError:  # guessing another encoding could turn names and signs into different ones
        raise Refused("unknown_encoding") from None
    except csv.Error as error:
        raise Refused("cell_too_long" if "field larger" in str(error) else "broken_file") from None


def inspect_csv(file: BinaryIO) -> dict[str, Any]:
    table = Table()
    with _csv_rows(file) as (encoding, delimiter, rows):
        for number, cells in rows:
            table.add(number, cells)
    sheets = [_describe(None, table, table.header()[1])]
    _require_a_table(sheets)
    return {"encoding": "utf-16" if encoding == "utf-16" else "utf-8", "delimiter": delimiter, "sheets": sheets}


# Excel


def _local(name: str) -> str:
    return name.rpartition(" ")[2]


class Workbook:
    """The parts of an .xlsx file that are needed, read piece by piece. Formulas are counted and never worked out."""

    def __init__(self, file: BinaryIO) -> None:
        try:
            self._zip = zipfile.ZipFile(file)
        except (zipfile.BadZipFile, NotImplementedError, ValueError, OSError):
            raise Refused("broken_file") from None
        self._read = 0
        self.dates_from_1904 = False
        self._check_entries(self._zip.infolist())

    def _check_entries(self, entries: list[zipfile.ZipInfo]) -> None:
        if len(entries) > MAX_ENTRIES:
            raise Refused("too_many_parts")
        names = [entry.filename for entry in entries]
        if len({name.lower() for name in names}) != len(names):
            raise Refused("broken_file")
        for entry in entries:
            name = entry.filename.lower()
            if "\\" in name or name.startswith("/") or ".." in name.split("/"):
                raise Refused("unsafe_path")
            if entry.flag_bits & 0x1:
                raise Refused("has_password")
            if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise Refused("broken_file")
            if "vbaproject" in name or "/macrosheets/" in name or "/activex/" in name:
                raise Refused("has_macros")
            if "/embeddings/" in name or name.endswith((".zip", ".xlsx", ".xlsm", ".xls", ".gz", ".7z", ".rar")):
                raise Refused("has_embedded_files")
            if "/externallinks/" in name or name.endswith("/connections.xml"):
                raise Refused("has_external_links")

    def _chunks(self, name: str) -> Iterator[bytes]:
        try:
            entry = self._zip.getinfo(name)
            size = 0
            with self._zip.open(entry) as part:
                while chunk := part.read(_CHUNK):
                    size += len(chunk)
                    self._read += len(chunk)
                    # Counted here, because the sizes that the file states about itself can be false.
                    if self._read > MAX_UNCOMPRESSED or size > max(RATIO_FLOOR, entry.compress_size * MAX_RATIO):
                        raise Refused("expands_too_much")
                    yield chunk
        except (KeyError, zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, OSError):
            raise Refused("broken_file") from None

    def parse(
        self,
        name: str,
        start: Callable[[str, dict[str, str]], None],
        end: Callable[[str], None] | None = None,
        text: Callable[[str], None] | None = None,
    ) -> None:
        """Names lose their namespace. A document type is refused, and without one there are no entities to expand."""

        def refuse(*_: object) -> NoReturn:
            raise Refused("broken_file")

        parser = expat.ParserCreate(namespace_separator=" ")
        parser.StartDoctypeDeclHandler = refuse
        parser.StartElementHandler = lambda tag, attributes: start(
            _local(tag), {_local(key): value for key, value in attributes.items()}
        )
        if end:
            parser.EndElementHandler = lambda tag: end(_local(tag))
        if text:
            parser.CharacterDataHandler = text
        try:
            for chunk in self._chunks(name):
                parser.Parse(chunk, False)
            parser.Parse(b"", True)
        except expat.ExpatError:
            raise Refused("broken_file") from None

    def relations(self, part: str) -> dict[str, tuple[str, str]]:
        """Id to type and full name of the target. A target outside the file is left out and never followed."""
        folder, base = posixpath.split(part)
        found: dict[str, tuple[str, str]] = {}

        def start(tag: str, attributes: dict[str, str]) -> None:
            if tag == "Relationship" and attributes.get("TargetMode", "").lower() != "external":
                target = posixpath.normpath(posixpath.join("/", folder, attributes.get("Target", ""))).lstrip("/")
                found[attributes.get("Id", "")] = (attributes.get("Type", "").rpartition("/")[2], target)

        self.parse(posixpath.join(folder, "_rels", f"{base}.rels"), start)
        return found

    def refuse_macros(self) -> None:
        def start(_: str, attributes: dict[str, str]) -> None:
            kind = attributes.get("ContentType", "").lower()
            if "macroenabled" in kind or "vbaproject" in kind:
                raise Refused("has_macros")

        self.parse("[Content_Types].xml", start)

    def sheets(self) -> tuple[list[tuple[str, str, bool]], str | None]:
        """The name, part and visibility of each sheet, and the part with the shared texts."""
        main = [target for kind, target in self.relations("").values() if kind == "officeDocument"]
        if len(main) != 1:
            raise Refused("broken_file")
        parts = self.relations(main[0])
        found: list[tuple[str, str, bool]] = []

        def start(tag: str, attributes: dict[str, str]) -> None:
            if tag == "workbookPr":
                self.dates_from_1904 = attributes.get("date1904") in ("1", "true")
            if tag != "sheet":
                return
            kind, target = parts.get(attributes.get("id", ""), ("", ""))
            if kind == "worksheet":  # a chart sheet has no cells
                found.append((attributes.get("name", ""), target, attributes.get("state", "visible") != "visible"))
            elif kind != "chartsheet":
                raise Refused("broken_file")
            if len(found) > MAX_SHEETS:
                raise Refused("too_many_sheets")

        self.parse(main[0], start)
        shared = [target for kind, target in parts.values() if kind == "sharedStrings"]
        return found, shared[0] if shared else None

    def shared_texts(self, part: str | None, wanted: set[int]) -> dict[int, str]:
        """Keeps only the wanted ones, because there can be millions."""
        if not wanted:
            return {}
        if part is None:
            raise Refused("broken_file")
        reader = _SharedTexts(wanted)
        self.parse(part, reader.start, reader.end, reader.text)
        if wanted - reader.found.keys():
            raise Refused("broken_file")
        return reader.found

    def all_shared_texts(self, part: str | None) -> dict[int, str]:
        if part is None:
            return {}
        reader = _SharedTexts(None)
        self.parse(part, reader.start, reader.end, reader.text)
        return reader.found


class _Text:
    """Collects the text of one cell, which arrives in pieces."""

    def __init__(self) -> None:
        self._pieces: list[str] = []
        self._length = 0
        self.is_open = False

    def reset(self) -> None:
        self._pieces.clear()
        self._length = 0

    def text(self, piece: str) -> None:
        if self.is_open:
            self._length += len(piece)
            if self._length > MAX_CELL:
                raise Refused("cell_too_long")
            self._pieces.append(piece)

    @property
    def value(self) -> str:
        return "".join(self._pieces)


class _SharedTexts(_Text):
    def __init__(self, wanted: set[int] | None) -> None:  # None for all of them
        super().__init__()
        self.found: dict[int, str] = {}
        self._wanted = wanted
        self._index = 0
        self._phonetic = 0

    def start(self, tag: str, _: dict[str, str]) -> None:
        if tag == "si":
            self.reset()
        elif tag == "rPh":  # a reading aid for Japanese, not part of the text
            self._phonetic += 1
        self.is_open = tag == "t" and not self._phonetic

    def end(self, tag: str) -> None:
        self.is_open = False
        if tag == "rPh":
            self._phonetic -= 1
        elif tag == "si":
            if self._wanted is None or self._index in self._wanted:
                self.found[self._index] = self.value
            self._index += 1


_REFERENCE = re.compile(r"([A-Z]{1,3})[0-9]{1,7}")


def _column(reference: str) -> int:
    match = _REFERENCE.fullmatch(reference)
    if not match:
        raise Refused("broken_file")
    position = 0
    for letter in match[1]:
        position = position * 26 + ord(letter) - 64
    return position


class _Sheet(_Text):
    """A cell is kept as its text, or as a number that points into the shared texts."""

    def __init__(self) -> None:
        super().__init__()
        self.table = Table()
        self.formulas = 0
        self.numbers: set[int] = set()  # the cells of this row that Excel stores as a number
        self._row = 0
        self._cells: dict[int, str | int] = {}
        self._position = 0
        self._kind = ""

    def start(self, tag: str, attributes: dict[str, str]) -> None:
        self.is_open = False
        if tag == "c":
            self.reset()
            reference = attributes.get("r")
            self._position = _column(reference) if reference else self._position + 1
            self._kind = attributes.get("t", "n")
        elif tag == "v" or (tag == "t" and self._kind == "inlineStr"):
            self.is_open = True
        elif tag == "f":
            self.formulas += 1
        elif tag == "row":
            number = attributes.get("r", str(self._row + 1))
            if not (number.isascii() and number.isdigit() and len(number) <= 7):
                raise Refused("broken_file")
            self._row = int(number)
            self._cells = {}
            self.numbers = set()
            self._position = 0

    def end(self, tag: str) -> None:
        self.is_open = False
        if tag == "c":
            value = self.value
            if not value or value.isspace():
                return
            if self._kind == "s":
                if not (value.isascii() and value.isdigit() and len(value) <= 9):
                    raise Refused("broken_file")
                self._cells[self._position] = int(value)
            else:
                self._cells[self._position] = value
                if self._kind == "n":
                    self.numbers.add(self._position)
        elif tag == "row":
            self.row_done(self._row, self._cells)

    def row_done(self, number: int, cells: dict[int, str | int]) -> None:
        self.table.add(number, cells)


def inspect_xlsx(file: BinaryIO) -> dict[str, Any]:
    workbook = Workbook(file)
    workbook.refuse_macros()
    parts, shared = workbook.sheets()
    read: list[tuple[str, bool, _Sheet]] = []
    for name, part, hidden in parts:
        sheet = _Sheet()
        workbook.parse(part, sheet.start, sheet.end, sheet.text)
        read.append((name, hidden, sheet))
    headers = [sheet.table.header()[1] for _, _, sheet in read]
    texts = workbook.shared_texts(shared, {cell for row in headers for cell in row.values() if isinstance(cell, int)})
    sheets = [
        _describe(
            name[:SHOWN_CHARACTERS],
            sheet.table,
            {position: texts[cell] if isinstance(cell, int) else cell for position, cell in header.items()},
            hidden=hidden,
            formulas=sheet.formulas,
        )
        for (name, hidden, sheet), header in zip(read, headers, strict=True)
    ]
    _require_a_table(sheets)
    return {"encoding": None, "delimiter": None, "sheets": sheets}


# Rows


class Picked:
    """Prints the wanted columns of the rows below the header. A number from Excel is printed as [text]."""

    def __init__(self, output: BinaryIO) -> None:
        self._output = output
        self._size = 0
        self.rows = 0

    def write(self, value: Any) -> None:
        line = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "surrogatepass") + b"\n"
        self._size += len(line)
        if self._size > MAX_ROWS_OUTPUT - 1024:  # leaves room for the last line
            raise Refused("too_many_rows")
        self._output.write(line)

    def row(self, pick: dict[str, Any], number: int, cells: dict[int, Any]) -> None:
        if number > pick["header_row"] and cells:
            self.rows += 1
            self.write([pick["sheet"], number, [cells.get(column) for column in pick["columns"]]])


class _PickedSheet(_Sheet):
    def __init__(self, picked: Picked, pick: dict[str, Any], texts: dict[int, str]) -> None:
        super().__init__()
        self._picked, self._pick, self._texts = picked, pick, texts

    def row_done(self, number: int, cells: dict[int, str | int]) -> None:
        shown: dict[int, Any] = {}
        for position, cell in cells.items():
            if isinstance(cell, int):
                if cell not in self._texts:
                    raise Refused("broken_file")
                shown[position] = self._texts[cell]
            else:
                shown[position] = [cell] if position in self.numbers else cell
        self._picked.row(self._pick, number, shown)


def print_rows(file_type: str, file: BinaryIO, picks: list[dict[str, Any]], output: BinaryIO) -> None:
    """The last line is an object, all others are lists. Without it, the caller must not trust the rows."""
    picked = Picked(output)
    end: dict[str, Any] = {"problem": None, "dates_from_1904": False}
    try:
        if file_type == "csv":
            (pick,) = picks
            with _csv_rows(file) as (_, _, rows):
                for number, cells in rows:
                    picked.row(pick, number, cells)
        else:
            workbook = Workbook(file)
            parts, shared = workbook.sheets()
            end["dates_from_1904"] = workbook.dates_from_1904
            texts = workbook.all_shared_texts(shared)
            for pick in picks:
                sheet = _PickedSheet(picked, pick, texts)
                workbook.parse(parts[pick["sheet"]][1], sheet.start, sheet.end, sheet.text)
    except Refused as refusal:
        end["problem"] = refusal.code
    except (MemoryError, RecursionError):
        end["problem"] = "too_complex"
    output.write(json.dumps(end | {"rows": picked.rows}).encode() + b"\n")


INSPECTORS: dict[str, Callable[[BinaryIO], dict[str, Any]]] = {"csv": inspect_csv, "xlsx": inspect_xlsx}


def inspect(file_type: str, file: BinaryIO) -> dict[str, Any]:
    try:
        return {"problem": None} | INSPECTORS[file_type](file)
    except Refused as refusal:
        return {"problem": refusal.code}
    except (MemoryError, RecursionError):
        return {"problem": "too_complex"}


def main(arguments: Iterable[str]) -> None:
    file_type, *options = arguments
    picks = json.loads(options.pop(1)) if options[:1] == ["--rows"] else None
    options = [option for option in options if option != "--rows"]
    output = sys.stdout.buffer
    for encoding in ("utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "cp437"):
        codecs.lookup(encoding)  # loads it, which is no longer possible afterwards
    if options != ["--without-limits"]:  # the caller allows it only for development on a computer that is not Linux
        _limit_resources(MAX_OUTPUT if picks is None else MAX_ROWS_OUTPUT)
        _limit_system_calls()
    output.write(b"ready\n")
    output.flush()
    if picks is None:
        output.write(json.dumps(inspect(file_type, sys.stdin.buffer)).encode())
    else:
        print_rows(file_type, sys.stdin.buffer, picks, output)
    output.flush()


if __name__ == "__main__":
    main(sys.argv[1:])
