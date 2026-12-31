"""Gate S over the whole API: one shop attacks another at every address, and buyer data reaches nothing that is kept.

Both shops hold the same reports, so the same order numbers and codes. A mix-up would not show in the figures alone, so
every answer is searched for the ids and names of the other shop, and its records are compared before and after.
"""

import io
import json
import logging
import uuid
import zipfile

import pytest
from app.sessions import Member, current_member
from support import ALL_TABLES
from test_analytics import JANUARY
from test_expenses import create
from test_held_rows import FILE as HELD_FILE
from test_held_rows import decide
from test_identification import ORDERS, add_account, inspected
from test_importing import previewed, saved
from test_payouts import confirm, one
from test_products import code_of, cost, product
from test_uploads import send, start
from test_validation import report, validate

pytestmark = pytest.mark.usefixtures("held_as_before")

# They need no workspace. Each has its own tests for what it gives away.
WITHOUT_A_WORKSPACE = {
    ("GET", "/health"),
    ("GET", "/health/cleanup"),
    ("GET", "/ready"),
    ("POST", "/v1/auth/login"),
    ("POST", "/v1/auth/logout"),
    ("POST", "/v1/auth/logout-everywhere"),
    ("POST", "/v1/auth/password-link"),
    ("POST", "/v1/auth/password"),
    ("POST", "/v1/leads"),
}


class Shop:
    """A workspace with a record of every kind."""

    def __init__(self, browser, new_organization, provider, name: str) -> None:
        self.name = name
        self.email = f"{name}-{uuid.uuid4().hex}@example.com".lower()
        self.id = new_organization(name, self.email)
        self.person = person = browser()
        person.sign_in(self.email)
        self.user = str(provider.users[self.email])
        self.account = add_account(person, name=f"{name} account")
        self.upload, _ = saved(person, HELD_FILE)
        decide(person, self.upload, 8)
        rows = person.get(f"/v1/uploads/{self.upload}/held-rows").json()["rows"]
        self.held = [row["id"] for row in rows]
        self.payout = one(person)
        confirm(person, self.payout)
        self.code = code_of(product(person, "CUP", **JANUARY))
        self.cost = cost(person, product(person, "CUP", **JANUARY))["id"]
        self.expense = create(person, description=f"{name} rent")["id"]
        self.open = start(person)
        self.inspected = inspected(person, HELD_FILE)
        self.previewed, _ = previewed(person, HELD_FILE.replace(b"S-1", b"S-2"))


def attacks(shop: Shop) -> dict[tuple[str, str], list[tuple[str, dict]]]:
    """For every address that works inside a workspace, requests that name the records of `shop`."""
    uploads = [shop.upload, shop.open, shop.inspected, shop.previewed]
    entry = {
        "amount": "1.00", "description": "attack", "date": "2026-01-02", "category": "Rent", "treatment": "operating",
        "currency": "AED",
    }  # fmt: skip
    key = {"Idempotency-Key": str(uuid.uuid4())}
    name = {"account_id": shop.payout["account_id"], "payout_ref": shop.payout["payout_ref"], "currency": "AED"}
    row_ids = {"row_ids": shop.held}

    def each(tail: str, **more) -> list[tuple[str, dict]]:
        return [(f"/v1/uploads/{upload}{tail}", more) for upload in uploads]

    def reading(path: str) -> list[tuple[str, dict]]:
        return [(path, {"params": JANUARY})]

    return {
        ("GET", "/v1/auth/me"): [("/v1/auth/me", {})],
        ("PUT", "/v1/auth/organization"): [("/v1/auth/organization", {"json": {"organization_id": shop.id}})],
        ("POST", "/v1/auth/organization"): [("/v1/auth/organization", {"headers": {"X-Organization-Id": shop.id}})],
        ("PUT", "/v1/organization"): [("/v1/organization", {"json": {"name": "x", "organization_id": shop.id}})],
        ("GET", "/v1/members"): [("/v1/members", {})],
        ("POST", "/v1/members"): [
            (
                "/v1/members",
                {
                    "json": {"email": f"new-{uuid.uuid4().hex}@example.com", "role": "viewer"},
                    "headers": {"X-Organization-Id": shop.id},
                },
            )
        ],
        ("DELETE", "/v1/members/{user_id}"): [(f"/v1/members/{shop.user}", {})],
        ("POST", "/v1/members/{user_id}/invitation"): [(f"/v1/members/{shop.user}/invitation", {})],
        ("POST", "/v1/issues"): [("/v1/issues", {"json": {"organization_id": shop.id}})],
        ("GET", "/v1/marketplace-accounts"): [("/v1/marketplace-accounts", {})],
        ("POST", "/v1/marketplace-accounts"): [
            (
                "/v1/marketplace-accounts",
                {"json": {"marketplace": "noon", "display_name": "x", "organization_id": shop.id}},
            )
        ],
        ("GET", "/v1/currencies"): [("/v1/currencies", {})],
        ("GET", "/v1/expenses"): [("/v1/expenses", {})],
        ("POST", "/v1/expenses"): [("/v1/expenses", {"json": entry | {"organization_id": shop.id}, "headers": key})],
        ("PUT", "/v1/expenses/{expense_id}"): [(f"/v1/expenses/{shop.expense}", {"json": entry | {"version": 1}})],
        ("DELETE", "/v1/expenses/{expense_id}"): [(f"/v1/expenses/{shop.expense}", {})],
        ("POST", "/v1/expenses/{expense_id}/restore"): [(f"/v1/expenses/{shop.expense}/restore", {})],
        ("POST", "/v1/expenses/{expense_id}/reverse"): [
            (f"/v1/expenses/{shop.expense}/reverse", {"json": {}, "headers": key})
        ],
        ("GET", "/v1/uploads"): [("/v1/uploads", {})],
        ("POST", "/v1/uploads"): [("/v1/uploads", {"headers": {"X-Organization-Id": shop.id}})],
        ("GET", "/v1/uploads/{upload_id}"): each(""),
        ("POST", "/v1/uploads/{upload_id}/files"): each(
            "/files",
            params={"file_type": "csv"},
            content=b"a,b\n1,2\n",
            headers={"Content-Type": "application/octet-stream"},
        ),
        ("POST", "/v1/uploads/{upload_id}/cancel"): each("/cancel"),
        ("POST", "/v1/uploads/{upload_id}/inspect"): each("/inspect"),
        ("POST", "/v1/uploads/{upload_id}/identify"): each("/identify", json={"marketplace_account_id": shop.account}),
        ("POST", "/v1/uploads/{upload_id}/map"): each("/map"),
        ("POST", "/v1/uploads/{upload_id}/validate"): each("/validate"),
        ("POST", "/v1/uploads/{upload_id}/preview"): each("/preview"),
        ("POST", "/v1/uploads/{upload_id}/confirm"): each(
            "/confirm", json={"preview_fingerprint": "0" * 64, "currency": "AED"}, headers=key
        ),
        ("PUT", "/v1/uploads/{upload_id}/currency"): each("/currency", json={"currency": "USD", "instead_of": "AED"}),
        ("POST", "/v1/uploads/{upload_id}/reset"): [
            request for was_saved in (True, False) for request in each("/reset", json={"was_saved": was_saved})
        ],
        ("GET", "/v1/saved-history"): [("/v1/saved-history", {"params": {"marketplace_account_id": shop.account}})],
        ("POST", "/v1/saved-history/clear"): [
            (
                "/v1/saved-history/clear",
                {"json": {"marketplace_account_id": shop.account, "uploads": uploads, "confirm": "CLEAR"}},
            )
            for uploads in (0, 1, 2)
        ],
        ("GET", "/v1/uploads/{upload_id}/result"): each("/result"),
        ("GET", "/v1/uploads/{upload_id}/held-rows"): each("/held-rows"),
        ("POST", "/v1/uploads/{upload_id}/held-rows/decide"): each(
            "/held-rows/decide", json=row_ids | {"classification": "sale"}
        ),
        ("POST", "/v1/uploads/{upload_id}/held-rows/reopen"): each("/held-rows/reopen", json=row_ids),
        ("GET", "/v1/overview"): reading("/v1/overview"),
        ("GET", "/v1/advisor/flags"): reading("/v1/advisor/flags"),
        ("GET", "/v1/analytics"): reading("/v1/analytics"),
        ("GET", "/v1/analytics/orders"): reading("/v1/analytics/orders"),
        ("GET", "/v1/analytics/orders/{account_id}/{order_ref}"): [(f"/v1/analytics/orders/{shop.account}/404-1", {})],
        ("GET", "/v1/payouts"): reading("/v1/payouts"),
        ("POST", "/v1/payouts/confirm"): [
            (
                "/v1/payouts/confirm",
                {
                    "json": name
                    | {"bank_amount": "1.00", "received_on": "2026-01-16", "expected": shop.payout["expected"]}
                },
            )
        ],
        ("POST", "/v1/payouts/take-back"): [("/v1/payouts/take-back", {"json": name})],
        ("GET", "/v1/reconciliation"): reading("/v1/reconciliation"),
        ("GET", "/v1/fees"): reading("/v1/fees"),
        ("GET", "/v1/products"): reading("/v1/products"),
        ("POST", "/v1/products/costs"): [
            (
                "/v1/products/costs",
                {
                    "json": shop.code
                    | {
                        "unit_cost": "9.00",
                        "effective_from": "2026-01-02",
                        "replaces": shop.cost,
                        "currency": "AED",
                    }
                },
            )
        ],
        ("POST", "/v1/products/costs/{cost_id}/take-back"): [(f"/v1/products/costs/{shop.cost}/take-back", {})],
        ("POST", "/v1/products/join"): [("/v1/products/join", {"json": shop.code | {"to": None}})],
        ("GET", "/v1/exports/everything"): [("/v1/exports/everything", {})],
        ("GET", "/v1/exports/{kind}"): [
            (f"/v1/exports/{kind}", {"params": JANUARY})
            for kind in ("statement-lines", "held-rows", "orders", "payouts", "products", "expenses")
        ],
    }


@pytest.fixture
def shops(browser, new_organization, provider) -> tuple[Shop, Shop]:
    return tuple(Shop(browser, new_organization, provider, name) for name in ("Attacker", "Victim"))


def records(owner, shop: Shop) -> dict[str, list[str]]:
    """Every row of the shop as text, so that any change shows."""
    found = {}
    for table in ALL_TABLES:
        column = "id" if table == "organizations" else "organization_id"
        rows = owner.execute(f"select t::text from app.{table} as t where {column} = %s", [shop.id])
        found[table] = sorted(row for (row,) in rows)
    return found


def private(owner, shop: Shop) -> set[str]:
    """What identifies the shop: the id of each of its records, and its names."""
    found = {shop.id, shop.user, shop.name, shop.email}
    for table in ALL_TABLES:
        column = "id" if table == "organizations" else "organization_id"
        found |= {str(id_) for (id_,) in owner.execute(f"select id from app.{table} where {column} = %s", [shop.id])}
    return found


def readable(response) -> str:
    """The text of an answer. A ZIP file is unpacked, so that nothing hides in the compression."""
    if response.headers.get("content-type", "").startswith("application/zip"):
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            return "\n".join(archive.read(name).decode("utf-8-sig") for name in archive.namelist())
    return response.text


def test_no_address_is_forgotten(api, shops):
    addresses = {(method.upper(), path) for path, methods in api.openapi()["paths"].items() for method in methods}
    assert addresses == attacks(shops[1]).keys() | WITHOUT_A_WORKSPACE


def attack_everything(person, victim: Shop, secrets: set[str], worst: int = 499) -> dict[str, set[int]]:
    """Sends every request. Returns the status codes, and fails when an answer holds something of the victim."""
    answers: dict[str, set[int]] = {}
    for (method, address), requests in attacks(victim).items():
        for path, details in requests:
            response = person.request(method, path, **details)
            assert response.status_code <= worst, (method, path, response.text)
            text = readable(response)
            assert not [secret for secret in secrets if secret in text], (method, path)
            answers.setdefault(f"{method} {address}", set()).add(response.status_code)
    return answers


def test_one_shop_reaches_nothing_of_another(owner, shops):
    """An owner of one shop, signed in properly, who knows every id of the other."""
    attacker, victim = shops
    before, secrets = records(owner, victim), private(owner, victim)
    assert len(secrets) > 25 and all(before[table] for table in ("statement_lines", "payout_confirmations", "expenses"))
    answers = attack_everything(attacker.person, victim, secrets - {victim.email})
    assert records(owner, victim) == before
    for address, codes in answers.items():
        if "{" in address and "{kind}" not in address:
            assert codes == {404}, address
    assert answers["PUT /v1/auth/organization"] == {404}
    # The attacker's own shop answered, so the requests were real ones.
    assert answers["GET /v1/analytics"] == answers["GET /v1/exports/everything"] == {200}


def test_the_database_alone_keeps_them_apart(owner, api, shops):
    """The API's own checks are off: it believes that the attacker owns the victim's shop. Only RLS is left."""
    attacker, victim = shops
    before, secrets = records(owner, victim), private(owner, victim)

    def believe_anything() -> Member:
        return Member(api.state.database, uuid.uuid4(), uuid.UUID(attacker.user), uuid.UUID(victim.id), "owner")

    api.dependency_overrides[current_member] = believe_anything
    try:
        # The API does not expect this, so a refusal by the database is a 500 here.
        attacker.person._transport.raise_server_exceptions = False
        attack_everything(attacker.person, victim, secrets - {victim.email}, worst=500)
        empty = attacker.person.get("/v1/expenses").json()
        assert empty["expenses"] == []
        assert attacker.person.get("/v1/payouts", params=JANUARY).json()["payouts"] == []
        assert attacker.person.get("/v1/uploads").json()["uploads"] == []
    finally:
        api.dependency_overrides.clear()
    assert records(owner, victim) == before


BUYER = {
    "buyer-name": "Fatima Exampleton",
    "buyer-email": "fatima.exampleton@example.com",
    "buyer-phone-number": "+971509988776",
    "recipient-name": "Omar Recipientson",
    "ship-address-1": "Villa 77 Invented Street",
    "ship-city": "Testville",
    "ship-state": "Emirate of Nowhere",
    "ship-postal-code": "PO-998877",
    "gift-message-text": "Happy birthday dear Testina",
}


def buyer_file() -> bytes:
    order = {
        "amazon-order-id": "404-1", "purchase-date": "2026-01-02T10:00:00+00:00", "order-status": "Shipped",
        "sku": "M-1", "item-status": "Shipped", "quantity": "1", "currency": "AED", "item-price": "105.00",
        "item-tax": "5.00", "sales-channel": "Amazon.ae",
    }  # fmt: skip
    headers = [*(name for name in ORDERS if name not in BUYER), *BUYER]
    odd = {"amazon-order-id": "404-9", "item-price": "a lot"}  # cannot be read, so it is held
    return report(headers, [order | BUYER, order | BUYER | odd])


def test_buyer_data_is_kept_nowhere(owner, owner_browser, api, raw_folder, caplog, capfd):
    """An orders report full of buyer data goes through every stage: saved, held for review, refused and cancelled."""
    caplog.set_level(logging.DEBUG)
    person = owner_browser
    answers = []
    # What is shown and kept of the held row must follow the same list of columns.
    upload, result = saved(person, buyer_file())
    assert (result["rows"]["converted"], result["rows"]["held_for_review"]) == (1, 1), result
    answers.append(json.dumps(result))
    answers += [person.get(f"/v1/uploads/{upload}{tail}").text for tail in ("", "/result", "/held-rows")]
    unknown = inspected(person, ("\n".join(["who,what", *(f'"{v}",1' for v in BUYER.values())])).encode())
    refused = person.post(
        f"/v1/uploads/{unknown}/identify",
        json={"marketplace_account_id": person.get("/v1/marketplace-accounts").json()[0]["id"]},
    )
    answers.append(refused.text)
    # It waits for the member, who can say what its columns hold. Then it goes like every other file
    person.post(f"/v1/uploads/{unknown}/cancel")
    cancelled = start(person)
    send(person, cancelled, buyer_file())
    person.post(f"/v1/uploads/{cancelled}/cancel")
    broken = start(person)
    send(person, broken, b"PK\x03\x04" + buyer_file(), "xlsx")
    answers.append(person.post(f"/v1/uploads/{broken}/inspect").text)
    answers.append(validate(person, broken).text)
    answers.append(readable(person.get("/v1/exports/everything")))

    dump = []
    tables = owner.execute(
        "select table_schema, table_name from information_schema.tables"
        " where table_schema in ('app', 'outreach') and table_type = 'BASE TABLE'"
    ).fetchall()
    assert len(tables) >= 23
    for schema, table in tables:
        dump += [row for (row,) in owner.execute(f'select t::text from "{schema}"."{table}" as t')]
    printed = capfd.readouterr()
    places = {
        "database": "\n".join(dump),
        "log": caplog.text + printed.out + printed.err,
        "answers": "\n".join(answers),
        "raw files": "\n".join(p.read_bytes().decode(errors="replace") for p in raw_folder.rglob("*") if p.is_file()),
    }
    assert "404-1" in places["database"], "the reports were not saved, so the search would prove nothing"
    for place, text in places.items():
        for name, value in BUYER.items():
            assert value not in text, (place, name)
        assert "509988776" not in text, (place, "the phone number, written in another way")
