"""Checks a deployed API with invented data: sign-in, two separate organizations, roles, expenses, uploads and sign-out.

It needs only Python, and three users who all have the password in CHECK_PASSWORD. The first two each own exactly one
organization. The third has only the one that a first sign-in gives, and joins the first during the check.
See docs/STAGING_SETUP.md.
It deletes what it creates, except one saved statement, which each new check replaces, and one upload that is left open
to see that its file is deleted after 24 hours. Deleted entries stay in the history, as they do for everyone.
Never use it on production.
"""

import base64
import csv
import hashlib
import io
import json
import os
import re
import sys
import urllib.error
import urllib.request
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

API = os.environ.get("CHECK_API_URL", "https://api.ledgerpulse.org")
ORIGIN = os.environ.get("CHECK_ORIGIN", "https://app.ledgerpulse.org")
SITE = os.environ.get("CHECK_SITE_ORIGIN", "https://ledgerpulse.org")
DOMAIN = os.environ.get("CHECK_EMAIL_DOMAIN", "ledgerpulse.org")
PASSWORD = os.environ.get("CHECK_PASSWORD", "")
OWNER_A, OWNER_B, VIEWER = (f"{name}@{DOMAIN}" for name in ("check-owner-a", "check-owner-b", "check-viewer"))

EXPENSES = "/v1/expenses"
ACCOUNTS = "/v1/marketplace-accounts"
SETTLEMENT = (
    "settlement-id settlement-start-date settlement-end-date deposit-date total-amount currency transaction-type "
    "order-id amount-type amount-description amount posted-date sku quantity-purchased buyer-name"
).split()
PAYOUTS = (
    "Payout ID|Period Start|Period End|Payout Date|Bank Account (IBAN)|Currency|Total Sales (AED)|Total Returns (AED)|"
    "Total Commissions (AED)|Total Fulfillment/Shipping (AED)|Total VAT on Fees (AED)|Reserve / Hold (AED)|"
    "Net Payout Amount (AED)|Bank Reference|Payout Status"
).split("|")
PAYOUT = "INVENTED-1,2026-01-01,2026-01-14,2026-01-16,AE00INVENTED,AED,1000,100,150,0,0,0,750,X,Paid"
UPLOADS = "/v1/uploads"
ENTRY = {
    "amount": "105.00",
    "vat_amount": "5.00",
    "description": "Staging check",
    "date": "2026-01-15",
    "category": "Other",
    "note": "",
    "treatment": "operating",
    "currency": "AED",
}
failures = 0


def check(name: str, passed: bool, seen: object = "") -> None:
    global failures
    failures += not passed
    print(f"{'ok  ' if passed else 'FAIL'}  {name}" + ("" if passed else f"  (got: {str(seen)[:200]})"), flush=True)


class Stop(Exception):
    """The rest cannot be checked."""


class Person:
    def __init__(self) -> None:
        self.cookie = ""
        self.csrf = ""
        self.set_cookie = ""

    def call(self, method: str, path: str, body: object = None, **headers: str) -> tuple[int, object]:
        sent = {
            "Origin": ORIGIN,
            "User-Agent": "seller-finance-check",
            "Cookie": self.cookie,
            "X-CSRF-Token": self.csrf,
        }
        if body is not None:
            sent["Content-Type"] = "application/octet-stream" if isinstance(body, bytes) else "application/json"
        sent |= {name.replace("_", "-"): value for name, value in headers.items()}
        data = body if body is None or isinstance(body, bytes) else json.dumps(body).encode()
        request = urllib.request.Request(API + path, data, {k: v for k, v in sent.items() if v}, method=method)
        try:
            response = urllib.request.urlopen(request, timeout=30)
        except urllib.error.HTTPError as error:
            response = error
        except OSError as error:
            raise Stop(f"{API} does not answer: {error}") from None
        with response:
            content = response.read()
            if response.headers.get("Content-Type") == "application/zip":
                return response.status, content
            text = content.decode()
            self.set_cookie = response.headers.get("Set-Cookie") or ""
            try:
                return response.status, json.loads(text) if text else None
            except ValueError:
                return response.status, text

    def sign_in(self, email: str) -> dict:
        status, me = self.call("POST", "/v1/auth/login", {"email": email, "password": PASSWORD})
        if status != 200:
            raise Stop(f"{email.split('@')[0]} cannot sign in: {status} {me}")
        self.cookie = self.set_cookie.split(";")[0]
        self.csrf = me["csrf_token"]
        return me

    def create(self, body: dict, key: str) -> tuple[int, dict]:
        return self.call("POST", EXPENSES, body, Idempotency_Key=key)

    def listed(self) -> tuple[set, Decimal]:
        _, body = self.call("GET", f"{EXPENSES}?currency=AED")
        return {entry["id"] for entry in body["expenses"]}, Decimal(body["totals"]["actual_operating_total"])


def owner(email: str) -> tuple[Person, str]:
    person = Person()
    me = person.sign_in(email)
    organizations = me["organizations"]
    if [item["role"] for item in organizations] != ["owner"]:
        raise Stop(f"{email.split('@')[0]} must own exactly one organization, and has {len(organizations)}")
    return person, organizations[0]["id"]


def run() -> None:
    a, organization_a = owner(OWNER_A)
    attributes = {part.strip().lower() for part in a.set_cookie.split(";")[1:]}
    check("the cookie is HttpOnly, Secure and SameSite=Lax", {"httponly", "secure", "samesite=lax"} <= attributes)
    check("the cookie belongs to one host", a.cookie.startswith("__Host-") and "domain" not in a.set_cookie.lower())
    b, organization_b = owner(OWNER_B)
    check("the two owners have different organizations", organization_a != organization_b)

    before, total_before = a.listed()
    key = str(uuid.uuid4())
    status, entry = a.create(ENTRY, key)
    if status != 201:
        raise Stop(f"an expense cannot be saved: {status} {entry}")
    path = f"{EXPENSES}/{entry['id']}"
    try:
        expenses(a, entry, key, before, total_before)
        separation(a, b, organization_a, path)
        viewer(a, path)
        uploads(a, b)
        overdue_files(a)
        hostile_file(a)
        report(a, b)
        noon_payouts(a)
        without_currency(a)
        unknown_layout(a)
        order_amounts(a)
        currencies(a, b)
        start_over(a, b)
        month_of_files(a, b)
        analytics(a, b)
        orders(a, b)
        overview(a, b)
        payouts(a, b)
        fees_and_products(a, b)
        exports(a, b)
        issues(a)
        password_links()
        invitations(a, b)
        leads()
    finally:
        status, _ = a.call("DELETE", path)
        check("the entry is deleted again", status == 204, status)
    check("the total is back where it was", a.listed() == (before, total_before))
    signing_out(a, b)


def expenses(a: Person, entry: dict, key: str, before: set, total_before: Decimal) -> None:
    check("amounts come back as text", (entry["amount"], entry["vat_amount"]) == ("105.00", "5.00"), entry)
    check("it is not marked as a sample", entry["is_sample"] is False)
    check("the total went up by the amount", a.listed() == (before | {entry["id"]}, total_before + 105), a.listed())
    status, again = a.create(ENTRY, key)
    check("a retry saves nothing new", (status, again) == (200, entry), status)
    status, _ = a.create(ENTRY | {"amount": "106.00"}, key)
    check("the same key with other details is refused", status == 409, status)
    status, _ = a.create(ENTRY | {"amount": 105.0}, str(uuid.uuid4()))
    check("an amount that is a JSON number is refused", status == 422, status)
    path = f"{EXPENSES}/{entry['id']}"
    status, changed = a.call("PUT", path, ENTRY | {"note": "Edited", "version": entry["version"]})
    check("an edit is saved", (status, changed["note"]) == (200, "Edited"), changed)
    status, _ = a.call("PUT", path, ENTRY | {"version": entry["version"]})
    check("an edit of an old version is refused", status == 409, status)
    status, reversal = a.call("POST", f"{path}/reverse", {}, Idempotency_Key=str(uuid.uuid4()))
    check("a reversal cancels the entry", (status, reversal["amount"]) == (201, "-105.00"), reversal)
    check("the total shows the reversal", a.listed()[1] == total_before)
    status, _ = a.call("DELETE", f"{EXPENSES}/{reversal['id']}")
    check("the reversal is deleted again", status == 204, status)


def separation(a: Person, b: Person, organization_a: str, path: str) -> None:
    entry_id = path.rsplit("/", 1)[1]
    check("B does not see the entry of A", entry_id not in b.listed()[0])
    unknown = f"{EXPENSES}/{uuid.uuid4()}"
    for name, method, suffix, body in (
        ("edit", "PUT", "", ENTRY | {"version": 2}),
        ("delete", "DELETE", "", None),
        ("restore", "POST", "/restore", None),
        ("reverse", "POST", "/reverse", {}),
    ):
        extra = {"Idempotency_Key": str(uuid.uuid4())} if name == "reverse" else {}
        theirs = b.call(method, path + suffix, body, **extra)
        missing = b.call(method, unknown + suffix, body, **extra)
        check(f"B cannot {name} it, and cannot tell that it exists", theirs[0] == 404 and theirs == missing, theirs)
    status, _ = b.call("PUT", "/v1/auth/organization", {"organization_id": organization_a})
    check("B cannot switch to the organization of A", status == 404, status)
    seen = b.call("GET", f"{EXPENSES}?organization_id={organization_a}", X_Organization_Id=organization_a)[1]
    check("naming the organization of A changes nothing", entry_id not in str(seen))
    emails = {member["email"] for member in b.call("GET", "/v1/members")[1]}
    check("B sees only the members of B, with their email", emails == {OWNER_B}, len(emails))
    status, _ = a.call("POST", EXPENSES, ENTRY, Idempotency_Key=str(uuid.uuid4()), X_CSRF_Token="wrong")
    check("a change without the right CSRF token is refused", status == 403, status)
    status, _ = a.call("POST", EXPENSES, ENTRY, Idempotency_Key=str(uuid.uuid4()), Origin="https://evil.example")
    check("a change from another website is refused", status == 403, status)
    status, _ = a.call("POST", "/v1/organizations", {"name": "Mine"})
    check("an owner cannot create an organization", status == 404, status)


def viewer(a: Person, path: str) -> None:
    alone = Person()
    me = alone.sign_in(VIEWER)
    own = me["active_organization_id"]
    check(
        "someone who was added nowhere has a workspace of their own",
        [o["id"] for o in me["organizations"]] == [own],
        me,
    )
    check("and sees nothing of A there", path.rsplit("/", 1)[1] not in alone.listed()[0])
    _, again = alone.call("POST", "/v1/auth/organization")
    check("asking for another workspace gives none", again["organizations"] == me["organizations"], again)
    status, _ = alone.call("PUT", "/v1/organization", {"name": "Check C"})
    check("an owner can name their workspace", status == 204, status)
    status, member = a.call("POST", "/v1/members", {"email": VIEWER, "role": "viewer"})
    if status != 201:
        check("a viewer can be added", False, (status, member))
        return
    try:
        person = Person()
        me = person.sign_in(VIEWER)
        joined = {o["id"]: o["role"] for o in me["organizations"]}
        check("the viewer joins the organization of A only", joined.pop(own, "") == "owner" and len(joined) == 1, me)
        status, me = person.call("PUT", "/v1/auth/organization", {"organization_id": next(iter(joined))})
        check("and is a viewer there", (status, list(joined.values())) == (200, ["viewer"]), me)
        check("the viewer sees the entry", path.rsplit("/", 1)[1] in person.listed()[0])
        status, _ = person.create(ENTRY, str(uuid.uuid4()))
        check("the viewer cannot add an entry", status == 403, status)
        status, _ = person.call("DELETE", path)
        check("the viewer cannot delete the entry", status == 403, status)
        status, _ = person.call("POST", "/v1/members", {"email": OWNER_B, "role": "viewer"})
        check("the viewer cannot add members", status == 403, status)
    finally:
        status, _ = a.call("DELETE", f"/v1/members/{member['user_id']}")
        check("the viewer is removed", status == 204, status)
    status, _ = person.call("GET", EXPENSES)
    check("a removed member is out at once", status == 401, status)
    me = Person().sign_in(VIEWER)
    check("and keeps only their own workspace", [o["id"] for o in me["organizations"]] == [own], me)


def uploads(a: Person, b: Person) -> None:
    status, upload = a.call("POST", UPLOADS)
    if status != 201:
        check("an upload can be started", False, (status, upload))
        return
    path = f"{UPLOADS}/{upload['id']}"
    content = b"order_ref,amount\nINVENTED-1,10.00\n"
    try:
        status, file = a.call("POST", f"{path}/files?file_type=csv", content)
        check("a file is stored", status == 201, (status, file))
        if status == 201:
            check("it arrived unchanged", file["sha256"] == hashlib.sha256(content).hexdigest(), file)
            check(
                "sending it again adds nothing", a.call("POST", f"{path}/files?file_type=csv", content) == (200, file)
            )
        status, _ = a.call("POST", f"{path}/files?file_type=xlsx", b"%PDF-1.7 invented")
        check("a file that is no table is refused", status == 422, status)
        status, same = a.call("POST", f"{path}/files?file_type=xlsx", content)
        check("a wrong ending does not matter", (status, same.get("file_type")) == (200, "csv"), (status, same))
        status, _ = a.call("POST", f"{path}/files?file_type=csv", b"a" * (20 * 1024 * 1024 + 1))
        check("a file over 20 MB is refused", status == 413, status)
        missing = b.call("GET", f"{UPLOADS}/{uuid.uuid4()}")
        check("B cannot see the upload", missing[0] == 404 and b.call("GET", path) == missing)
        status, _ = b.call("POST", f"{path}/files?file_type=csv", content)
        check("B cannot add a file to it", status == 404, status)
        status, _ = b.call("POST", f"{path}/cancel")
        check("B cannot cancel it", status == 404, status)
        status, _ = b.call("POST", f"{path}/inspect")
        check("B cannot have it opened", status == 404, status)
        status, result = a.call("POST", f"{path}/inspect")
        opened = status == 200 and result["upload"]["state"] == "inspected"
        check("the file is opened in the locked-down process", opened, (status, result))
        if opened:
            check("its header is found", result["files"][0]["sheets"][0]["headers"] == ["order_ref", "amount"], result)
    finally:
        status, ended = a.call("POST", f"{path}/cancel")
        check("the upload is cancelled", status == 200 and ended["state"] == "cancelled", (status, ended))
        gone = status == 200 and bool(ended["files"]) and all(item["raw_deleted_at"] for item in ended["files"])
        check("the store confirms that the file is deleted", gone, ended)


def overdue_files(a: Person) -> None:
    """Leaves one upload open on purpose. A check on a later day sees whether its file was deleted after 24 hours."""
    status, body = a.call("GET", "/health/cleanup")
    check("the automatic deletion is running", status == 200, (status, body))
    status, listed = a.call("GET", UPLOADS)
    if status != 200:
        check("the uploads can be listed", False, (status, listed))
        return
    now = datetime.now(UTC)
    waiting = [file for upload in listed["uploads"] for file in upload["files"] if not file["raw_deleted_at"]]
    late = [file for file in waiting if datetime.fromisoformat(file["raw_expires_at"]) < now - timedelta(minutes=15)]
    check("no file waits longer than its limit", not late, late)
    expired = [upload for upload in listed["uploads"] if upload["state"] == "expired" and upload["files"]]
    # The list ends after the newest ones, so an expired upload can be missing here. Open ones always come first, and
    # /health/cleanup looks at every file and fails when one is still stored an hour after its limit.
    print(f"      {len(expired)} of the listed uploads have expired, and {len(waiting)} files are within their limit")
    if not waiting:
        status, upload = a.call("POST", UPLOADS)
        path = f"{UPLOADS}/{upload['id']}/files?file_type=csv" if status == 201 else UPLOADS
        status, file = a.call("POST", path, b"order_ref,amount\nINVENTED-LEFT-BEHIND,1.00\n")
        check("a file is left behind for a later check", status == 201, (status, file))


def hostile_file(a: Person) -> None:
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/vbaProject.bin", "invented")
    status, upload = a.call("POST", UPLOADS)
    if status != 201:
        check("a second upload can be started", False, (status, upload))
        return
    path = f"{UPLOADS}/{upload['id']}"
    a.call("POST", f"{path}/files?file_type=xlsx", packed.getvalue())
    status, result = a.call("POST", f"{path}/inspect")
    ended = result["upload"] if status == 200 else {}
    check("a file with macros is refused", ended.get("failure_code") == "has_macros", (status, result))
    check("and deleted", bool(ended) and all(item["raw_deleted_at"] for item in ended["files"]), ended)
    if ended.get("state") != "failed":
        a.call("POST", f"{path}/cancel")


def account(person: Person, marketplace: str = "amazon_ae") -> str:
    """The one of an earlier check, because an account cannot be deleted."""
    _, accounts = person.call("GET", ACCOUNTS)
    name = "Staging check"
    found = [item["id"] for item in accounts if (item["marketplace"], item["display_name"]) == (marketplace, name)]
    if not found:
        _, created = person.call("POST", ACCOUNTS, {"marketplace": marketplace, "display_name": name})
        found = [created["id"]]
    return found[0]


def report(a: Person, b: Person) -> None:
    facts = "INVENTED-1\t2026-01-01\t2026-01-14\t2026-01-16\t{}\tAED\t"
    # New each time, because a file can be saved only once. The statement replaces the one of the last check.
    order = f"404-{uuid.uuid4().hex[:12]}"
    row = f"INVENTED-1\t\t\t\t\t\tOrder\t{order}\tItemPrice\t{{}}\t{{}}\t{{}}\tCUP\t1\tInvented Buyer"
    rows = [facts.format("88.00"), row.format("Never seen", "-12.50", "2026-01-05")]
    # Without a date and wholly in quotes, as in a file of the product owner that was once held as a whole
    rows.append('"' + row.format("Principal", "100.00", "") + '"')
    rows.append(row.format("Commission", "unreadable", "2026-01-05"))
    content = "\n".join(["\t".join(SETTLEMENT), *rows])
    status, upload = a.call("POST", UPLOADS)
    if status != 201:
        check("a third upload can be started", False, (status, upload))
        return
    path = f"{UPLOADS}/{upload['id']}"
    try:
        a.call("POST", f"{path}/files?file_type=csv", content.encode())
        a.call("POST", f"{path}/inspect")
        own, foreign = account(a), account(b)
        status, _ = a.call("POST", f"{path}/identify", {"marketplace_account_id": foreign})
        check("A cannot use B's marketplace account", status == 404, status)
        status, _ = b.call("POST", f"{path}/identify", {"marketplace_account_id": foreign})
        check("B cannot identify A's upload", status == 404, status)
        status, found = a.call("POST", f"{path}/identify", {"marketplace_account_id": own})
        check("an Amazon.ae settlement is recognised", found.get("report_type") == "amazon_ae_settlement_v2", found)
        status, _ = b.call("POST", f"{path}/map")
        check("B cannot map it", status == 404, status)
        status, mapped = a.call("POST", f"{path}/map")
        done = status == 200 and mapped["upload"]["state"] == "mapped"
        check("its columns are mapped", done, (status, mapped))
        if done:
            columns = mapped["files"][0]["sheets"][0]["columns"]
            dropped = [column["header"] for column in columns if column["field"] is None]
            check("and the unknown column is dropped", dropped == ["buyer-name"], dropped)
        status, _ = b.call("POST", f"{path}/validate")
        check("B cannot validate it", status == 404, status)
        status, read = a.call("POST", f"{path}/validate")
        done = status == 200 and read["upload"]["state"] == "validated"
        check("its rows are read", done, (status, read))
        if done:
            (statement,) = read["converted"]["statements"]
            gap = (statement["balance"], statement["read_total"], statement["difference"])
            check("a gap of 0.50 is found", gap[1:] == ("87.50", "-0.50") and gap[0] != "passed", gap)
            check("a quoted row without a date is read", statement.get("rows_without_date") == 1, statement)
            totals = {total["line_type"]: total["amount"] for total in statement["totals"]}
            check("an unknown label is a line of its own", totals == {"sale": "100.00", "unmapped": "-12.50"}, totals)
            reasons = [entry["reason"] for entry in read["held_for_review"]["reasons"]]
            check("a row without a readable amount is held", reasons == ["unreadable_amount"], reasons)
            check("no buyer is in the answer", "Invented Buyer" not in str(read), read)
        if save(a, b, path):
            held_rows(a, b, path)
            same_file_again(a, content.encode(), upload["id"], own)
    finally:
        a.call("POST", f"{path}/cancel")


def save(a: Person, b: Person, path: str) -> bool:
    status, shown = a.call("POST", f"{path}/preview")
    counts = shown.get("rows", {})
    both = (counts.get("converted"), counts.get("held_for_review"))
    check("the preview shows what is converted and what is held", both == (2, 1), (status, shown))
    body = {"preview_fingerprint": shown.get("preview_fingerprint"), "currency": "AED"}
    key = {"Idempotency-Key": f"check-{path[-36:]}"}
    status, _ = b.call("POST", f"{path}/confirm", body, **key)
    check("B cannot confirm it", status == 404, status)
    status, _ = a.call("POST", f"{path}/confirm", {"preview_fingerprint": "0" * 64, "currency": "AED"}, **key)
    check("another preview cannot be confirmed", status == 409, status)
    status, saved = a.call("POST", f"{path}/confirm", body, **key)
    done = status == 200 and saved["upload"]["state"] == "processed"
    check("what was confirmed is saved", done and saved["converted"] == shown["converted"], (status, saved))
    status, again = a.call("POST", f"{path}/confirm", body, **key)
    check("a retry saves nothing twice", (status, again) == (200, saved), (status, again))
    status, _ = b.call("GET", f"{path}/result")
    check("B cannot see the result", status == 404, status)
    check("the raw file is deleted", done and all(f["raw_deleted_at"] for f in saved["upload"]["files"]), saved)
    return bool(done)


def held_rows(a: Person, b: Person, path: str) -> None:
    """Says what the held row is, and takes it back, because the next checks need a row that waits."""

    def payout() -> tuple[str, int]:
        _, seen = a.call("GET", "/v1/analytics?from=2020-01-01&to=2100-12-31&currency=AED")
        (statement,) = [row for row in seen["statements"] if row["upload_id"] == path[-36:]]
        return statement["net_payout"], statement["manual_rows"]

    status, listed = a.call("GET", f"{path}/held-rows")
    done = status == 200 and listed["waiting"] == 1
    check("the held row waits for a decision", done, (status, listed))
    if not done:
        return
    body = {"row_ids": [listed["rows"][0]["id"]], "classification": "commission", "amount": "-7.50"}
    status, _ = b.call("GET", f"{path}/held-rows")
    check("B cannot see A's held rows", status == 404, status)
    status, _ = b.call("POST", f"{path}/held-rows/decide", body)
    check("B cannot decide about them", status == 404, status)
    status, _ = a.call("POST", f"{path}/held-rows/decide", {**body, "amount": None})
    check("a row without an amount is not accepted as it is", status == 409, status)
    status, listed = a.call("POST", f"{path}/held-rows/decide", body)
    check("the held row can be classified by hand", status == 200 and listed["waiting"] == 0, (status, listed))
    check("it then counts, and is marked as decided by hand", payout() == ("80.00", 1), payout())
    status, listed = a.call("POST", f"{path}/held-rows/reopen", {"row_ids": body["row_ids"]})
    check("the decision can be taken back", status == 200 and listed["waiting"] == 1, (status, listed))
    check("the row then counts nowhere", payout() == ("87.50", 0), payout())


def same_file_again(a: Person, content: bytes, saved_id: str, account_id: str) -> None:
    status, upload = a.call("POST", UPLOADS)
    if status != 201:
        check("the same file can be uploaded again", False, (status, upload))
        return
    path = f"{UPLOADS}/{upload['id']}"
    try:
        a.call("POST", f"{path}/files?file_type=csv", content)
        a.call("POST", f"{path}/inspect")
        a.call("POST", f"{path}/identify", {"marketplace_account_id": account_id})
        for step in ("map", "validate"):
            a.call("POST", f"{path}/{step}")
        status, shown = a.call("POST", f"{path}/preview")
        rebuild = shown.get("rebuild") or {}
        same = rebuild.get("replaced_uploads") == [saved_id] and rebuild.get("changes_nothing") is True
        check("the same file is compared with what was saved from it", status == 200 and same, (status, shown))
        body = {"preview_fingerprint": shown.get("preview_fingerprint"), "currency": "AED"}
        status, _ = a.call("POST", f"{path}/confirm", body, **{"Idempotency-Key": f"check-{path[-36:]}"})
        check("and is not saved twice", status == 409, status)
    finally:
        a.call("POST", f"{path}/cancel")


def noon_payouts(a: Person) -> None:
    status, upload = a.call("POST", UPLOADS)
    if status != 201:
        check("a fourth upload can be started", False, (status, upload))
        return
    path = f"{UPLOADS}/{upload['id']}"
    try:
        a.call("POST", f"{path}/files?file_type=csv", (",".join(PAYOUTS) + "\n" + PAYOUT + "\n").encode())
        a.call("POST", f"{path}/inspect")
        status, _ = a.call("POST", f"{path}/identify", {"marketplace_account_id": account(a)})
        check("a Noon report does not fit an Amazon.ae account", status == 409, status)
        status, found = a.call("POST", f"{path}/identify", {"marketplace_account_id": account(a, "noon")})
        check("a Noon payout summary is recognised", found.get("report_type") == "noon_payout_summary", found)
        status, mapped = a.call("POST", f"{path}/map")
        done = status == 200 and mapped["upload"]["state"] == "mapped"
        check("its columns are mapped too", done, (status, mapped))
        if done:
            columns = mapped["files"][0]["sheets"][0]["columns"]
            dropped = [column["header"] for column in columns if column["field"] is None]
            check("the bank account is dropped", dropped == ["Bank Account (IBAN)", "Bank Reference"], dropped)
        status, read = a.call("POST", f"{path}/validate")
        found = [payout["amount"] for payout in read.get("converted", {}).get("payouts", [])]
        check("a Noon payout adds up", found == ["750.00"], (status, read))
    finally:
        a.call("POST", f"{path}/cancel")


def without_currency(a: Person) -> None:
    """A table of settlements that names no currency, with one row that does not add up."""
    status, upload = a.call("POST", UPLOADS)
    if status != 201:
        check("a fifth upload can be started", False, (status, upload))
        return
    path = f"{UPLOADS}/{upload['id']}"
    content = (
        b"Settlement ID,Settlement date,Gross,Fees,Refunds,Net amount\nINVENTED-9,2026-01-14,100.0,-10.0,0.0,95.0\n"
    )
    try:
        a.call("POST", f"{path}/files?file_type=csv", content)
        a.call("POST", f"{path}/inspect")
        own = {"marketplace_account_id": account(a)}
        status, found = a.call("POST", f"{path}/identify", own)
        waits = found.get("needs") == "currency" and found["upload"]["state"] == "inspected"
        check("a report without a currency is not taken as AED", status == 200 and waits, (status, found))
        status, found = a.call("POST", f"{path}/identify", own | {"currency": "AED"})
        check("it goes on once a member says so", found.get("report_type") == "settlement_overview", (status, found))
        for step in ("map", "validate"):
            a.call("POST", f"{path}/{step}")
        status, shown = a.call("POST", f"{path}/preview")
        rows = shown.get("rows", {})
        check("a row that does not add up is held", rows.get("held_for_review") == 1 and not rows["converted"], shown)
        body = {"preview_fingerprint": shown.get("preview_fingerprint"), "currency": "AED"}
        status, _ = a.call("POST", f"{path}/confirm", body, **{"Idempotency-Key": f"check-{path[-36:]}"})
        check("nothing is saved if no row was converted", status == 409, status)
    finally:
        status, ended = a.call("POST", f"{path}/cancel")
        check("and the upload can be cancelled", status == 200 and ended["state"] == "cancelled", (status, ended))


def unknown_layout(a: Person) -> None:
    """A table that the app has never seen is matched by hand, and is not refused."""
    status, upload = a.call("POST", UPLOADS)
    if status != 201:
        check("a sixth upload can be started", False, (status, upload))
        return
    path = f"{UPLOADS}/{upload['id']}"
    # A new name each time, because a layout is remembered once it was matched
    content = f"When,What {uuid.uuid4().hex[:8]},Thing,How much\n2026-01-05,Sold,CUP,100.00\n".encode()
    try:
        _, file = a.call("POST", f"{path}/files?file_type=csv", content)
        a.call("POST", f"{path}/inspect")
        own = {"marketplace_account_id": account(a, "noon")}
        status, found = a.call("POST", f"{path}/identify", own)
        check("an unknown layout asks for its columns", found.get("needs") == "columns", (status, found))
        columns = {"1": "posted_on", "2": "line_type", "3": "marketplace_sku", "4": "net_amount"}
        chosen = {"file_id": file["id"], "sheet_number": 1, "columns": columns}
        body = own | {"report_type": "noon_transactions", "currency": "AED", "sheets": [chosen]}
        status, found = a.call("POST", f"{path}/identify", body)
        check("and is read once they are matched", found.get("report_type") == "noon_transactions", (status, found))
        a.call("POST", f"{path}/map")
        _, read = a.call("POST", f"{path}/validate")
        check("none of its rows is held", read.get("rows", {}).get("converted") == 1, read)
    finally:
        a.call("POST", f"{path}/cancel")


def order_amounts(a: Person) -> None:
    """An order of two units counts with the value of both, and not with the price of one."""
    status, upload = a.call("POST", UPLOADS)
    if status != 201:
        check("an upload for the orders can be started", False, (status, upload))
        return
    path = f"{UPLOADS}/{upload['id']}"
    content = (
        "Order Number,SKU,Partner SKU,Order Date,Quantity,Unit Price (AED),Gross Order Value (AED),"
        "Seller Discount (AED),Customer Paid (AED),Order Status,Currency\n"
        f"N-{uuid.uuid4().hex[:8]},Z1,CUP,2026-01-05,2,50.00,100.00,10.00,90.00,Delivered,AED\n"
    ).encode()
    try:
        a.call("POST", f"{path}/files?file_type=csv", content)
        a.call("POST", f"{path}/inspect")
        a.call("POST", f"{path}/identify", {"marketplace_account_id": account(a, "noon")})
        a.call("POST", f"{path}/map")
        _, read = a.call("POST", f"{path}/validate")
        orders = (read.get("converted") or {}).get("orders") or {}
        found = tuple(orders.get(name) for name in ("quantity", "item_price", "discount"))
        check("two units of 50.00 are an order of 100.00", found == (2, "100.00", "10.00"), found)
    finally:
        a.call("POST", f"{path}/cancel")


def currencies(a: Person, b: Person) -> None:
    """A report in pounds is saved only once that is confirmed, stays apart from AED, and can be changed later."""
    name = "Currency (check)"
    _, accounts = a.call("GET", ACCOUNTS)
    own = next((one["id"] for one in accounts if one["display_name"] == name), None)
    if own is None:
        own = a.call("POST", ACCOUNTS, {"marketplace": "amazon_ae", "display_name": name})[1]["id"]
    row = "INVENTED-GBP\t2026-01-01\t2026-01-14\t2026-01-16\t\t{}\tOrder\t404-{}\tItemPrice\tPrincipal\t70.00\t"
    row += "2026-01-05\tCUP\t1\t"
    span = "/v1/analytics?from=2020-01-01&to=2100-12-31&currency="

    def payout(code: str) -> str:
        return a.call("GET", span + code)[1]["figures"]["net_payout"]["amount"]

    def identified(*codes: str) -> tuple[str, dict]:
        path = f"{UPLOADS}/{a.call('POST', UPLOADS)[1]['id']}"
        rows = [row.format(code, number) for number, code in enumerate(codes)]
        a.call("POST", f"{path}/files?file_type=csv", "\n".join(["\t".join(SETTLEMENT), *rows]).encode())
        a.call("POST", f"{path}/inspect")
        return path, a.call("POST", f"{path}/identify", {"marketplace_account_id": own, "replace": True})[1]

    path, found = identified("GBP", "USD")
    a.call("POST", f"{path}/cancel")
    said = (found.get("needs"), (found.get("currency_found") or {}).get("found"))
    check("a file in two currencies asks, and is not added up", said == ("currency", "mixed"), found)

    path, found = identified("GBP")
    try:
        check("the currency of a file is found", (found.get("needs"), found.get("currency")) == (None, "GBP"), found)
        for step in ("map", "validate"):
            a.call("POST", f"{path}/{step}")
        _, shown = a.call("POST", f"{path}/preview")
        body = {"preview_fingerprint": shown.get("preview_fingerprint"), "rebuild_anyway": True}
        key = {"Idempotency-Key": f"check-{path[-36:]}"}
        status, _ = a.call("POST", f"{path}/confirm", body, **key)
        check("nothing is saved before the currency is confirmed", status == 409, status)
        dirhams, euros = payout("AED"), Decimal(payout("EUR"))
        status, saved = a.call("POST", f"{path}/confirm", body | {"currency": "GBP"}, **key)
        check("the report is saved in pounds", status == 200 and saved["upload"]["currency"] == "GBP", (status, saved))
        check("and changes nothing in AED", payout("AED") == dirhams, (dirhams, payout("AED")))
        pounds = Decimal(payout("GBP"))
        change = {"currency": "EUR", "instead_of": "GBP"}
        status, _ = b.call("PUT", f"{path}/currency", change)
        check("B cannot change its currency", status == 404, status)
        status, changed = a.call("PUT", f"{path}/currency", change)
        check("A can change it", (status, changed.get("currency")) == (200, "EUR"), (status, changed))
        moved = (pounds - Decimal(payout("GBP")), Decimal(payout("EUR")))
        # An earlier check left the same statement in euros, and saving this one replaced it
        check("the money moves over and counts once", moved == (70, 70), (moved, euros))
    finally:
        a.call("POST", f"{path}/cancel")


def start_over(a: Person, b: Person) -> None:
    """A saved report is taken back, saved again and then deleted, in a shop of its own. Nothing else may change."""
    name = "Start over (check)"
    _, accounts = a.call("GET", ACCOUNTS)
    own = next((one["id"] for one in accounts if one["display_name"] == name), None)
    if own is None:
        own = a.call("POST", ACCOUNTS, {"marketplace": "amazon_ae", "display_name": name})[1]["id"]
    row = "INVENTED-AGAIN\t2026-01-01\t2026-01-14\t2026-01-16\t\tAED\tOrder\t404-AGAIN\tItemPrice\tPrincipal\t30.00\t"
    content = "\n".join(["\t".join(SETTLEMENT), row + "2026-01-05\tCUP\t1\t"]).encode()

    def payout(person: Person) -> Decimal:
        _, seen = person.call("GET", "/v1/analytics?from=2020-01-01&to=2100-12-31&currency=AED")
        return Decimal(seen["figures"]["net_payout"]["amount"])

    def saved() -> str:
        path = f"{UPLOADS}/{a.call('POST', UPLOADS)[1]['id']}"
        a.call("POST", f"{path}/files?file_type=csv", content)
        a.call("POST", f"{path}/inspect")
        a.call("POST", f"{path}/identify", {"marketplace_account_id": own})
        for step in ("map", "validate"):
            a.call("POST", f"{path}/{step}")
        _, shown = a.call("POST", f"{path}/preview")
        body = {"preview_fingerprint": shown.get("preview_fingerprint"), "currency": "AED"}
        status, _ = a.call("POST", f"{path}/confirm", body, **{"Idempotency-Key": f"check-{path[-36:]}"})
        if status != 200:
            a.call("POST", f"{path}/cancel")
        return path

    def history(person: Person) -> tuple[int, dict]:
        return person.call("GET", f"/v1/saved-history?marketplace_account_id={own}")

    def clear(person: Person, uploads: int, word: str = "CLEAR") -> tuple[int, dict]:
        body = {"marketplace_account_id": own, "uploads": uploads, "confirm": word}
        return person.call("POST", "/v1/saved-history/clear", body)

    clear(a, history(a)[1]["uploads"])  # of a check that stopped halfway
    before, others = payout(a), payout(b)
    path = saved()
    check("a report for the reset is saved", payout(a) == before + 30, (before, payout(a)))
    status, _ = b.call("POST", f"{path}/reset", {"was_saved": True})
    check("B cannot reset it", status == 404, status)
    status, _ = a.call("POST", f"{path}/reset", {"was_saved": False})
    check("a reset of something else than A saw is refused", status == 409, status)
    status, back = a.call("POST", f"{path}/reset", {"was_saved": True})
    check("A can reset it", (status, back.get("state")) == (200, "reset"), (status, back))
    check("and it counts nowhere", payout(a) == before, (before, payout(a)))
    saved()
    check("saved again, it counts once", payout(a) == before + 30, (before, payout(a)))
    status, found = history(a)
    check("the history of its shop is counted", (found.get("uploads"), found.get("saved_reports")) == (2, 1), found)
    check("B cannot see that history", history(b)[0] == 404)
    check("B cannot clear it", clear(b, 2)[0] == 404)
    check("clearing needs the exact word", clear(a, 2, "clear")[0] == 422)
    check("and the number that A saw", clear(a, 1)[0] == 409)
    status, gone = clear(a, 2)
    check("A can clear the history of one shop", (status, gone) == (200, found), (status, gone))
    check("its uploads are gone", a.call("GET", path)[0] == 404)
    check("and no other figure changed", (payout(a), payout(b)) == (before, others), (before, others))


MONTH = Path(__file__).parents[1] / "fixtures" / "noon_month"
SHOP = "Month of files (check)"


def month_of_files(a: Person, b: Person) -> None:
    """Ten invented files at once, as the upload page sends them: each report gets an upload of its own."""
    _, accounts = a.call("GET", ACCOUNTS)
    own = next((one["id"] for one in accounts if one["display_name"] == SHOP), None)
    if own is None:
        own = a.call("POST", ACCOUNTS, {"marketplace": "noon", "display_name": SHOP})[1]["id"]
    files = [path.read_bytes() for path in sorted(MONTH.glob("*.xlsx"))]
    check("the ten files are here", len(files) == 10, len(files))
    reports: list[list[str]] = [[] for _ in files]
    done: list[str] = []
    asked: list[str] = []
    kinds: list[str | None] = [None]
    while kinds:
        kind = kinds.pop(0)
        mine = [file for file, some in zip(files, reports, strict=True) if kind is None or kind in some]
        status, upload = a.call("POST", UPLOADS)
        if status != 201:
            check("an upload for each report can be started", False, (status, upload))
            return
        path = f"{UPLOADS}/{upload['id']}"
        try:
            for file in mine:
                a.call("POST", f"{path}/files?file_type=xlsx", file)
            a.call("POST", f"{path}/inspect")
            said = {"marketplace_account_id": own, "replace": True} | ({"report_type": kind} if kind else {})
            status, found = a.call("POST", f"{path}/identify", said)
            if status == 200 and found["needs"] == "currency":
                asked.append(found["report_type"])
                status, found = a.call("POST", f"{path}/identify", said | {"currency": "AED"})
            if status != 200 or found["needs"]:
                check(f"{kind or 'the first report'} is recognised", False, (status, found))
                return
            if kind is None:
                reports = [file["reports"] for file in found["files"]]
                check("no file is set aside", all(reports), reports)
                kind = found["report_type"]
                kinds = [one for one in dict.fromkeys(one for some in reports for one in some) if one != kind]
            a.call("POST", f"{path}/map")
            a.call("POST", f"{path}/validate")
            status, shown = a.call("POST", f"{path}/preview")
            fingerprint = shown.get("preview_fingerprint") if status == 200 else None
            check(
                f"every row of {kind} is understood",
                fingerprint and not shown["rows"]["held_for_review"],
                (status, shown),
            )
            body = {"preview_fingerprint": fingerprint, "rebuild_anyway": True, "currency": "AED"}
            status, saved = a.call("POST", f"{path}/confirm", body, Idempotency_Key=f"check-{path[-36:]}")
            check(f"{kind} is saved", status == 200, (status, saved))
            done.append(kind)
        finally:
            a.call("POST", f"{path}/cancel")
    check("the files hold seven reports", len(done) == 7, done)
    check("only the fee documents, which name no currency, ask for it", asked == ["noon_fee_documents"], asked)
    address = "/v1/reconciliation?from=2026-11-01&to=2026-11-30&marketplace=noon&currency=AED"
    status, seen = a.call("GET", address)
    if status != 200:
        check("the month check answers", False, (status, seen))
        return
    check("every report of the month matches the others", (seen["state"], seen["problems"]) == ("matches", 0), seen)
    gaps = [(one["difference"], one["invoice_difference"]) for one in seen["statements"]]
    check("four statements match the account and the invoices", gaps == [("0.00", "0.00")] * 4, gaps)
    bank = (seen["arrived"], seen["arrived_amount"], seen["not_due_amount"])
    check("four payouts are at the bank and one is not due", bank == (4, "36864.86", "9551.18"), bank)
    closing = [(one["closing"], one["calculated"]) for one in seen["balances"]]
    check("the closing balance is as stated", closing == [("9551.18", "9551.18")], closing)
    _, figures = a.call("GET", "/v1/analytics?from=2026-11-01&to=2026-11-30&marketplace=noon&currency=AED")
    net = figures["figures"]["net_payout"]["amount"]
    check("sending the same files again changes no total", net == "36569.67", net)
    # B can have uploaded the same sample files, so the shops are compared and not the names of the statements
    theirs = {one["id"] for one in b.call("GET", ACCOUNTS)[1]}
    check("no marketplace account is of both", own not in theirs, (own, theirs))
    _, foreign = b.call("GET", address)
    shops = {one["account_id"] for part in ("statements", "payouts", "balances") for one in foreign[part]}
    check("B sees nothing of it", own not in shops and shops <= theirs, (own, shops, theirs))
    print(f"      B has {len(foreign['statements'])} statements of its own in that month")


def analytics(a: Person, b: Person) -> None:
    path = "/v1/analytics?from=2020-01-01&to=2100-12-31&currency=AED"
    status, seen = a.call("GET", path)
    done = status == 200 and bool(seen["statements"])
    check("the saved statements are in the analytics", done, (status, seen))
    if done:
        figures = seen["figures"]
        gross, net = (Decimal(figures[name]["amount"]) for name in ("gross_sales", "net_payout"))
        taken = sum(Decimal(item["amount"]) for item in seen["deductions"])
        added_up = gross + Decimal(seen["vat_on_sales_in_payout"]) - taken
        check("sales less everything taken out is the payout", added_up == net, (added_up, net))
        rows = [Decimal(row["net_payout"]) for row in seen["statements"] if row["is_counted"]]
        if seen["statements_total"] == len(seen["statements"]):
            check("the statements add up to the payout", sum(rows) == net, (sum(rows), net))
        held = figures["held"]["rows"] > 0
        check(
            "held rows keep it from being called matched",
            held and figures["net_payout"]["status"] != "matched",
            figures,
        )
    uploads_of = [{row["upload_id"] for row in person.call("GET", path)[1]["statements"]} for person in (a, b)]
    check("B sees no statement of A", not uploads_of[0] & uploads_of[1], uploads_of)
    status, _ = Person().call("GET", path)
    check("nobody sees them without signing in", status == 401, status)


def orders(a: Person, b: Person) -> None:
    """Follows the order of the settlement above, with a refund log that takes the place of the last check's."""
    span = "from=2020-01-01&to=2100-12-31&currency=AED"
    path = f"/v1/analytics/orders?{span}"
    status, seen = a.call("GET", path)
    done = status == 200 and bool(seen["items"])
    check("the order of the settlement is listed", done, (status, seen))
    if not done:
        return
    net = a.call("GET", f"/v1/analytics?{span}")[1]["figures"]["net_payout"]["amount"]

    def adds_up(strip: dict) -> bool:
        parts = [Decimal(stage["net_in_range"]) for stage in strip["stages"]]
        return str(sum(parts) + Decimal(strip["without_order"])) == strip["net_payout"] == net

    check("its steps add up to the net payout", adds_up(seen["strip"]), (seen["strip"], net))
    # Of the shop that the refund log is for, and not of the Noon files
    mine = a.call("GET", f"{path}&marketplace=amazon_ae")[1]["items"]
    item = next(row for row in mine if row["statements"] and row["account_id"] == account(a))
    known = (item["match"], item["match_reasons"])
    check("without an orders export it stays unmatched", known == ("unmatched", ["no_orders_export"]), item)

    status, upload = a.call("POST", UPLOADS)
    log = f"{UPLOADS}/{upload['id']}" if status == 201 else UPLOADS
    try:
        # The note differs each time. Without it, a check that picks the same order again sends a file that is saved
        rows = [
            ["Refund ID", "Order ID", "SKU", "Refund Date", "Refund Status", "Refund Amount", "Currency", "Note"],
            [
                "INVENTED-REFUND",
                item["order_ref"],
                item["sku"] or "",
                "2026-01-20",
                "Pending",
                "40.00",
                "AED",
                upload["id"],
            ],
        ]
        a.call("POST", f"{log}/files?file_type=csv", "\n".join(",".join(row) for row in rows).encode())
        a.call("POST", f"{log}/files?file_type=csv", b"not a report\nat all\n")
        a.call("POST", f"{log}/inspect")
        status, found = a.call("POST", f"{log}/identify", {"marketplace_account_id": account(a)})
        check("a refund log is recognised", found.get("report_type") == "refund_log", (status, found))
        set_aside = [file["refused_code"] for file in found["upload"]["files"]] if status == 200 else []
        check("a useless file next to it is only set aside", set_aside == [None, "no_table"], set_aside)
        a.call("POST", f"{log}/map")
        a.call("POST", f"{log}/validate")
        _, shown = a.call("POST", f"{log}/preview")
        body = {"preview_fingerprint": shown.get("preview_fingerprint"), "currency": "AED"}
        status, saved = a.call("POST", f"{log}/confirm", body, **{"Idempotency-Key": f"check-{log[-36:]}"})
        check("and saved", status == 200, (status, saved))
    finally:
        a.call("POST", f"{log}/cancel")

    _, seen = a.call("GET", f"{path}&stage=refund_pending")
    waiting = {(row["order_ref"], row["refund_requested"]) for row in seen["items"]}
    check("the order now waits for its refund", (item["order_ref"], "-40.00") in waiting, waiting)
    check("which takes nothing from the payout", adds_up(seen["strip"]), seen["strip"])
    one = f"/v1/analytics/orders/{item['account_id']}/{item['order_ref']}"
    status, detail = a.call("GET", one)
    right = status == 200 and [row["state"] for row in detail["records"]] == ["pending"]
    check("its page shows the statement and the refund", right and len(detail["statements"]) == 1, (status, detail))
    status, _ = b.call("GET", one)
    check("B cannot see the order", status == 404, status)
    # By account, because two shops can upload the same sample file and then have the same order numbers
    accounts = [{row["account_id"] for row in person.call("GET", path)[1]["items"]} for person in (a, b)]
    check("B sees no order of A", bool(accounts[0]) and not accounts[0] & accounts[1], accounts)
    status, _ = Person().call("GET", path)
    check("nobody sees orders without signing in", status == 401, status)


def overview(a: Person, b: Person) -> None:
    span = "from=2020-01-01&to=2100-12-31&currency=AED"
    status, seen = a.call("GET", f"/v1/overview?{span}")
    check("the overview shows figures", status == 200 and seen["statements"] > 0, (status, seen))
    if status != 200:
        return
    figures = a.call("GET", f"/v1/analytics?{span}")[1]["figures"]
    same = seen["expected_payout"]["amount"] == figures["net_payout"]["amount"]
    check("its payout is the one of the analytics", same, (seen["expected_payout"], figures["net_payout"]))
    steps = [step for step in seen["payout_bridge"] if step["key"] not in ("before_reserves", "payout")]
    first, others = steps[0], steps[1:]
    ends = {
        str(Decimal(first[mine]) + sum(Decimal(step[theirs]) for step in others))
        for mine, theirs in (("lowest", "highest"), ("highest", "lowest"))
    }
    check("its bridge ends at that payout", ends == {seen["expected_payout"]["amount"]}, (ends, seen["payout_bridge"]))
    open_figures = seen["held_rows"] or seen["lines_without_vat_facts"]
    honest = not open_figures or seen["contribution_after_marketplace_costs"]["status"] != "matched"
    check("a contribution with open questions is not called matched", honest, seen)

    path = f"/v1/advisor/flags?{span}"
    status, flags = a.call("GET", path)
    kinds = {flag["kind"] for flag in flags} if status == 200 else set()
    check(
        "it flags the missing product costs and bank deposits", {"missing_cogs", "unconfirmed_payout"} <= kinds, flags
    )
    for one in ("/v1/overview", "/v1/advisor/flags"):
        status, _ = Person().call("GET", f"{one}?{span}")
        check(f"nobody sees {one} without signing in", status == 401, status)
    names = [{name for flag in p.call("GET", path)[1] for name in flag["names"]} for p in (a, b)]
    check("no flag of B names something of A", not names[0] & names[1], names)


def payouts(a: Person, b: Person) -> None:
    span = "from=2020-01-01&to=2100-12-31&currency=AED"
    status, page = a.call("GET", f"/v1/payouts?{span}")
    rows = [row for row in page["payouts"] if row["payout_ref"] == "INVENTED-1"] if status == 200 else []
    check("the payouts page lists the statement", len(rows) == 1, (status, page))
    if not rows:
        return
    (row,) = rows
    where = {"account_id": row["account_id"], "payout_ref": row["payout_ref"], "currency": "AED"}
    if row["confirmation"]:  # Of a check that stopped halfway
        a.call("POST", "/v1/payouts/take-back", where)
    before = a.call("GET", f"/v1/analytics?{span}")[1]["figures"]["net_payout"]
    body = where | {"expected": row["expected"], "bank_amount": "80.00", "received_on": "2026-01-17"}
    status, _ = b.call("POST", "/v1/payouts/confirm", body)
    check("B cannot confirm A's payout", status == 404, status)
    status, _ = a.call("POST", "/v1/payouts/confirm", body | {"expected": "1.00"})
    check("an expected amount that nobody saw is refused", status == 409, status)
    status, said = a.call("POST", "/v1/payouts/confirm", body)
    found = (status, said.get("state"), (said.get("confirmation") or {}).get("difference"))
    check("a deposit that differs is saved as a difference", found == (201, "differs", "-8.00"), (status, said))
    flags = a.call("GET", f"/v1/advisor/flags?{span}")[1]
    check("and it is flagged", "bank_mismatch" in {flag["kind"] for flag in flags}, flags)
    after = a.call("GET", f"/v1/analytics?{span}")[1]["figures"]["net_payout"]
    check("no figure changed because of it", before["amount"] == after["amount"], (before, after))
    b.call("POST", "/v1/payouts/take-back", where)
    page = a.call("GET", f"/v1/payouts?{span}")[1]
    kept = [row["state"] for row in page["payouts"] if row["payout_ref"] == "INVENTED-1"]
    check("B cannot take it back", kept == ["differs"], kept)
    status, _ = a.call("POST", "/v1/payouts/take-back", where)
    check("A can take it back", status == 204, status)


def fees_and_products(a: Person, b: Person) -> None:
    span = "from=2020-01-01&to=2100-12-31&currency=AED"
    figures = a.call("GET", f"/v1/analytics?{span}")[1]["figures"]
    status, page = a.call("GET", f"/v1/fees?{span}")
    same = status == 200 and page["gross_sales"] == figures["gross_sales"]["amount"]
    check("the fees page has the sales of the analytics", same, (status, page))
    adds_up = status == 200 and sum(Decimal(group["amount"]) for group in page["groups"]) == Decimal(page["fees"])
    check("its groups add up to the fees", adds_up, page)

    status, page = a.call("GET", f"/v1/products?{span}")
    listings = [one for product in page["products"] for one in product["listings"]] if status == 200 else []
    code = next((one for one in listings if one["sku"] == "CUP"), None)
    check("the products page lists what was sold", code is not None, (status, page))
    for one in ("payouts", "fees", "products"):
        status, _ = Person().call("GET", f"/v1/{one}?{span}")
        check(f"nobody sees /v1/{one} without signing in", status == 401, status)
    if code is None:
        return
    body = {"account_id": code["account_id"], "sku": "CUP", "unit_cost": "40.00", "effective_from": "2019-01-01"}
    body["currency"] = "AED"
    status, _ = b.call("POST", "/v1/products/costs", body)
    check("B cannot save a cost for A's product", status == 404, status)
    status, cost = a.call("POST", "/v1/products/costs", body)
    check("a unit cost is saved", status == 201 and cost["unit_cost"] == "40.00", (status, cost))
    if status != 201:
        return
    status, _ = b.call("POST", f"/v1/products/costs/{cost['id']}/take-back")
    check("B cannot take it back", status == 404, status)
    status, _ = a.call("POST", f"/v1/products/costs/{cost['id']}/take-back")
    check("A can take the cost back", status == 204, status)


def exports(a: Person, b: Person) -> None:
    span = "from=2020-01-01&to=2100-12-31&currency=AED"
    _, formula = a.create(ENTRY | {"description": "=1+1", "note": "-1+1"}, str(uuid.uuid4()))
    status, text = a.call("GET", f"/v1/exports/expenses?{span}")
    check("expenses can be downloaded, with amounts as numbers", status == 200 and ",105.00,5.00," in text, status)
    check("a text that starts like a formula cannot run", ',"\'=1+1",' in text and ',"=1+1"' not in text, text)
    a.call("DELETE", f"{EXPENSES}/{formula['id']}")

    def lines(person: Person) -> list[dict[str, str]]:
        found, body = person.call("GET", f"/v1/exports/statement-lines?{span}")
        return list(csv.DictReader(io.StringIO(body.lstrip("\ufeff"), newline=""))) if found == 200 else []

    mine = lines(a)
    counted = [row for row in mine if row["Counts in the figures"] == "Yes"]
    total = sum((Decimal(row["Amount with VAT (AED)"]) for row in counted), Decimal(0))
    net = a.call("GET", f"/v1/analytics?{span}")[1]["figures"]["net_payout"]["amount"]
    check("the downloaded rows add up to the net payout", bool(counted) and total == Decimal(net), (total, net))
    # Two shops can upload the same sample file. The order of this check's settlement has a new number each time
    orders_of_a = {row["Order"] for row in mine if row["Statement"] in ("INVENTED-1", "INVENTED-GBP")} - {""}
    download = lines(b)
    check("B's download has no order of A", orders_of_a and not orders_of_a & {row["Order"] for row in download})
    _, own = b.call("GET", f"/v1/analytics?{span}")
    refs = {row["statement_ref"] for row in own["statements"]}
    theirs = {row["Statement"] for row in download if row["Counts in the figures"] == "Yes"}
    check("and only statements that B has itself", theirs <= refs, theirs - refs)
    status, content = a.call("GET", "/v1/exports/everything")
    names = zipfile.ZipFile(io.BytesIO(content)).namelist() if status == 200 else []
    check(
        "an owner can download all records", {"README.txt", "expenses.csv", "statement-lines.csv"} <= {*names}, status
    )


def issues(a: Person) -> None:
    """Sends nothing: every report on staging is an email to a real person."""
    report = {
        "reference": str(uuid.uuid4()),
        "kind": "other",
        "message": "Staging check",
        "page": "/analytics",
        "build": "unknown",
        "viewport": "1280x800",
        "occurred_at": "2026-12-26T00:00:00Z",
    }
    status, _ = Person().call("POST", "/v1/issues", report)
    check("a stranger cannot report an issue", status == 401, status)
    status, _ = a.call("POST", "/v1/issues", report | {"rows": "994810221,Order,Mona,50.00"})
    check("a report with rows attached is refused", status == 422, status)
    status, _ = a.call("POST", "/v1/issues", report | {"page": "/analytics?order=404-1234567-7654321"})
    check("and one whose page address holds an order", status == 422, status)


def password_links() -> None:
    """Asks for an address without an account, so no email goes out."""
    nobody = {"email": f"nobody-{uuid.uuid4().hex[:8]}@{DOMAIN}"}
    status, body = Person().call("POST", "/v1/auth/password-link", nobody)
    check("asking for a password link does not tell who has an account", (status, body) == (202, {"requested": True}))
    status, _ = Person().call("POST", "/v1/auth/password", {"token": "0" * 56, "password": "a much longer password"})
    check("a made-up link sets no password", status == 410, status)
    # The shape of what a link of Supabase's own emails ends in.
    token = f"{'e30'}.{'e30'}.{uuid.uuid4().hex}"
    status, _ = Person().call("POST", "/v1/auth/password", {"token": token, "password": "a much longer password"})
    check("a made-up access token sets no password", status == 410, status)
    status, _ = Person().call("POST", "/v1/auth/organization")
    check("only someone who is signed in gets a workspace", status == 401, status)


def invitations(a: Person, b: Person) -> None:
    """Sends nothing: every call is refused before an email."""
    _, body = a.call("GET", "/v1/members")
    me = next(one["user_id"] for one in body if one["email"] == OWNER_A)
    check("a member who has a password is not shown as waiting", not any(one["pending"] for one in body))
    status, _ = a.call("POST", f"/v1/members/{me}/invitation")
    check("a member who has a password gets no new invitation", status == 409, status)
    status, _ = b.call("POST", f"/v1/members/{me}/invitation")
    check("an owner cannot invite a member of another organization", status == 404, status)


def leads() -> None:
    """Saves nothing: a lead on staging is a real person who wrote."""
    lead = {"name": "Staging check", "email": "check@example.com", "region": "Dubai", "source": "check"}
    status, _ = Person().call("POST", "/v1/leads", lead | {"website": "https://example.com"})
    check("a visitor can reach the form of the public page", status == 202, status)
    status, _ = Person().call("POST", "/v1/leads", lead | {"email": "nobody"})
    check("and a wrong email is refused", status == 422, status)
    status, _ = Person().call("POST", "/v1/leads", lead | {"website": "https://example.com"}, Origin=SITE)
    check("so can one on the public pages' own address", status == 202, status)
    status, _ = Person().call("POST", "/v1/auth/login", {"email": "check@example.com", "password": "x"}, Origin=SITE)
    check("which cannot sign anyone in", status == 403, status)


class Unmoved(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_: object) -> None:
        return None


def seen_by_google(url: str) -> tuple[int, dict[str, str], str]:
    agent = "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"
    request = urllib.request.Request(url, headers={"User-Agent": agent})
    try:
        response = urllib.request.build_opener(Unmoved).open(request, timeout=30)
    except urllib.error.HTTPError as error:
        response = error
    except OSError as error:
        return 0, {}, str(error)
    with response:
        return response.status, {k.lower(): v for k, v in response.headers.items()}, response.read().decode()


def search_engines() -> None:
    status, headers, robots = seen_by_google(f"{SITE}/robots.txt")
    # A service on Render's free plan answers "Disallow: /" while it sleeps.
    check("search engines may read the public pages", status == 200 and "Disallow: /" not in robots, robots)
    status, headers, sitemap = seen_by_google(f"{SITE}/sitemap.xml")
    check("the sitemap is XML", (status, headers.get("content-type")) == (200, "application/xml"), (status, headers))
    pages = re.findall(r"<loc>([^<]+)</loc>", sitemap)
    check("and lists the public pages", f"{SITE}/" in pages and f"{SITE}/guides" in pages, pages)
    for page in pages:
        status, headers, text = seen_by_google(page)
        stated = re.findall(r'<link rel="canonical" href="([^"]+)"', text.split("</head>")[0])
        good = status == 200 and stated == [page] and "noindex" not in headers.get("x-robots-tag", "")
        check(f"{page} can be indexed under this address", good, (status, stated))
    www = SITE.replace("https://", "https://www.")
    for old, new in {
        f"{www}/": f"{SITE}/",
        f"{www}/guides": f"{SITE}/guides",
        f"{ORIGIN}/welcome": f"{SITE}/",
        f"{ORIGIN}/guides": f"{SITE}/guides",
        f"{ORIGIN}/guides/": f"{SITE}/guides",
        f"{ORIGIN}/guides/seller-ledger": f"{SITE}/guides/seller-ledger",
    }.items():
        status, headers, _ = seen_by_google(old)
        check(
            f"{old} moved for good", (status, headers.get("location")) == (301, new), (status, headers.get("location"))
        )
    for page in ("/", "/analytics", "/uploads"):
        _, headers, _ = seen_by_google(ORIGIN + page)
        check(f"{page} of the app stays out of search", "noindex" in headers.get("x-robots-tag", ""), headers)


def security_headers() -> None:
    """The browser runs only the scripts of our own build, and never over plain http."""
    for page in (f"{ORIGIN}/", f"{ORIGIN}/uploads", f"{ORIGIN}/analytics", f"{SITE}/", f"{SITE}/guides"):
        _, headers, text = seen_by_google(page)
        policy = headers.get("content-security-policy", "")
        rules = next((rule for rule in policy.split(";") if rule.strip().startswith("script-src")), "")
        # Structured data is in script elements too. A browser never runs those.
        inline = re.findall(r"<script(?![^>]*(?:\ssrc=|/ld\+json))[^>]*>(.*?)</script>", text, re.S)
        needed = {base64.b64encode(hashlib.sha256(script.encode()).digest()).decode() for script in inline}
        missing = [code for code in needed if f"'sha256-{code}'" not in rules]
        check(f"{page} runs only its own scripts", bool(inline) and "unsafe" not in rules and not missing, rules)
        check("and cannot be put in a frame", "frame-ancestors 'none'" in policy, policy)
        check("and is always asked over https", "max-age=" in headers.get("strict-transport-security", ""), headers)
    for path in ("/health", "/v1/auth/me", "/nothing-here"):
        _, headers, _ = seen_by_google(API + path)
        right = "strict-transport-security" in headers and "default-src 'none'" in headers["content-security-policy"]
        check(f"the API sends the same headers for {path}", right, headers)


def signing_out(a: Person, b: Person) -> None:
    status, _ = a.call("POST", "/v1/auth/logout")
    check("signing out works", status == 204, status)
    status, _ = a.call("GET", "/v1/auth/me")
    check("the old cookie no longer works", status == 401, status)
    laptop = Person()
    laptop.sign_in(OWNER_B)
    b.call("POST", "/v1/auth/logout-everywhere")
    status, _ = laptop.call("GET", "/v1/auth/me")
    check("signing out everywhere ends the other session", status == 401, status)


def main() -> int:
    if not PASSWORD:
        print("Set CHECK_PASSWORD first. See docs/STAGING_SETUP.md.")
        return 1
    try:
        run()
    except Stop as reason:
        check(f"stopped early: {reason}", False)
    if ORIGIN.startswith("https://"):  # a local run has no public pages
        search_engines()
        security_headers()
    print(f"\n{failures} failed" if failures else "\nall checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
