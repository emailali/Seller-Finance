"""Looks for keys and passwords in the tracked files, in every earlier version of them, and in built files.

    python3 tests/security/find_secrets.py                      tracked files
    python3 tests/security/find_secrets.py --history            and every earlier commit
    python3 tests/security/find_secrets.py frontend/.next/static  and the files that the browser gets

It prints where a match is, never the match itself.
"""

import base64
import re
import subprocess
import sys
from pathlib import Path

SHAPES = {
    "private key": rb"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----",
    "Supabase secret key": rb"\bsb_secret_[\w-]{16,}",
    "Resend key": rb"\bre_[A-Za-z0-9]{8,}_[A-Za-z0-9]{16,}",
    "GitHub token": rb"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{40,})",
    "Render key": rb"\brnd_[A-Za-z0-9]{20,}",
    "AWS key": rb"\bAKIA[0-9A-Z]{16}\b",
    "Slack token": rb"\bxox[abprs]-[\w-]{20,}",
    "Stripe key": rb"\b[rs]k_live_\w{20,}",
    "signed token": rb"\beyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{20,}",
    # On another computer: the tests use databases on this one.
    "database password": rb"postgres(?:ql)?://[^\s:/@'\"<>{}$]+:[^\s@'\"<>{}$]{6,}@(?!(?:127\.0\.0\.1|localhost|db|host|HOST)[:/])[\w.-]+",
    "value of a secret setting": (
        rb"(?m)^\s*(?:export )?(?:SESSION_SECRET|CSRF_SECRET|SUPABASE_SECRET_KEY|RESEND_API_KEY|CHECK_PASSWORD)"
        rb"\s*[=:]\s*['\"]?[A-Za-z0-9+/_-]{20,}"
    ),
}
PATTERNS = {name: re.compile(shape) for name, shape in SHAPES.items()}
# Settings that only the server may know, by name. A browser file that has one of them was built from the wrong code.
SERVER_ONLY = re.compile(
    rb"SESSION_SECRET|CSRF_SECRET|SUPABASE_SECRET_KEY|RESEND_API_KEY|MIGRATION_DATABASE_URL|service_role|LEADS_TO"
)
INVENTED = re.compile(rb"(.)\1{15,}|example|invented|local|tests-only")


def git(*command: str) -> bytes:
    return subprocess.run(["git", *command], check=True, capture_output=True).stdout


def search(where: str, content: bytes, in_browser: bool = False) -> list[str]:
    found = []
    for name, pattern in PATTERNS.items():
        for match in pattern.finditer(content):
            if not INVENTED.search(match.group()):
                found.append(f"{where}:{content.count(b'\n', 0, match.start()) + 1}: {name}")
    if in_browser and (match := SERVER_ONLY.search(content)):
        found.append(f"{where}: names the server setting {match.group().decode()}")
    return found


def test_the_shapes() -> None:
    """A search that finds nothing proves little until it has found something."""
    token = ".".join(base64.urlsafe_b64encode(part).decode().rstrip("=") for part in (b'{"alg":"x"}', b'{"a":"bcd"}'))
    planted = {
        "private key": "-----BEGIN " + "PRIVATE KEY-----",
        "Supabase secret key": "sb_" + "secret_a1b2c3d4e5f6g7h8i9",
        "Resend key": "re" + "_a1b2c3d4e5_f6g7h8i9j0k1l2m3n4",
        "GitHub token": "gh" + "p_a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6",
        "Render key": "rnd" + "_a1b2c3d4e5f6g7h8i9j0k1",
        "AWS key": "AK" + "IAA1B2C3D4E5F6G7H8",
        "Slack token": "xo" + "xb-1234567890-a1b2c3d4e5f6",
        "Stripe key": "sk_" + "live_a1b2c3d4e5f6g7h8i9j0",
        "signed token": token + ".a1b2c3d4e5f6g7h8i9j0k1",
        "database password": "postgresql://someone:" + "a1b2c3d4@db.somewhere.co:5432/postgres",
        "value of a secret setting": "SESSION_SECRET" + "=a1b2c3d4e5f6g7h8i9j0k1l2m3",
    }
    missed = [name for name, text in planted.items() if f"x:1: {name}" not in search("x", text.encode())]
    assert planted.keys() == SHAPES.keys(), "every shape needs an example"
    assert not missed, f"not found: {missed}"


def main() -> int:
    test_the_shapes()
    found = []
    tracked = git("ls-files", "-z").decode().split("\0")[:-1]
    for name in tracked:
        path = Path(name)
        if path.is_file():
            found += search(name, path.read_bytes())
        if path.name.startswith(".env") and not path.name.endswith(".example"):
            found.append(f"{name}: a file with settings must not be tracked")
    looked_at = [f"{len(tracked)} tracked files"]
    for argument in sys.argv[1:]:
        if argument == "--history":
            blobs = {}
            for line in git("rev-list", "--objects", "--all").decode().splitlines():
                code, _, name = line.partition(" ")
                if name:
                    blobs[code] = name
            count = 0
            for code, name in blobs.items():
                if git("cat-file", "-t", code).strip() == b"blob":
                    found += search(f"{name} (version {code[:10]})", git("cat-file", "blob", code))
                    count += 1
            looked_at.append(f"{count} versions of files in the history")
        else:
            files = [path for path in Path(argument).rglob("*") if path.is_file()]
            if not files:
                found.append(f"{argument} is empty, so nothing was checked")
            for path in files:
                found += search(str(path), path.read_bytes(), in_browser=True)
            looked_at.append(f"{len(files)} files in {argument}")
    print("Looked at", ", ".join(looked_at))
    for line in found:
        print("FAIL", line)
    if not found:
        print("ok    no keys, passwords or server settings")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
