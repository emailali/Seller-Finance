"""Many people at once on a deployed API: is it fast enough, and does everybody still see only their own data?

Uses the invented users and data of check.py, so run that first. Half of the clients are signed in to one organization
and half to the other, on the same pool of database connections. Every answer is compared with what that organization
got when it was alone, so a tenant context that leaks from one request to the next shows as a wrong answer.
It only reads. Never use it on production.
"""

import http.client
import json
import os
import random
import sys
import threading
import time
from urllib.parse import urlsplit

from check import API, ORIGIN, OWNER_A, OWNER_B, PASSWORD, Person, Stop, owner

CLIENTS = int(os.environ.get("LOAD_CLIENTS", "20"))
SECONDS = int(os.environ.get("LOAD_SECONDS", "60"))
SLOW = float(os.environ.get("LOAD_P95_SECONDS", "2"))
SPAN = "from=2020-01-01&to=2100-12-31"
PAGES = [
    "/v1/auth/me",
    "/v1/expenses",
    "/v1/uploads",
    *(f"/v1/{page}?{SPAN}" for page in ("overview", "advisor/flags", "analytics", "analytics/orders")),
    *(f"/v1/{page}?{SPAN}" for page in ("payouts", "fees", "products")),
]


class Client(threading.Thread):
    """One browser: it keeps its connection open and waits a little between two pages."""

    def __init__(self, person: Person, expected: dict[str, object], until: float) -> None:
        super().__init__(daemon=True)
        self.headers = {"Origin": ORIGIN, "Cookie": person.cookie, "User-Agent": "seller-finance-load-test"}
        self.expected = expected
        self.until = until
        self.times: dict[str, list[float]] = {page: [] for page in PAGES}
        self.problems: list[str] = []
        self.wrong: list[str] = []

    def run(self) -> None:
        address = urlsplit(API)
        make = http.client.HTTPSConnection if address.scheme == "https" else http.client.HTTPConnection
        connection = make(address.netloc, timeout=30)
        while time.monotonic() < self.until:
            page = random.choice(PAGES)
            started = time.monotonic()
            try:
                connection.request("GET", page, headers=self.headers)
                response = connection.getresponse()
                body = response.read()
            except OSError as error:
                self.problems.append(f"{page.split('?')[0]}: {type(error).__name__}")
                connection.close()
                continue
            self.times[page].append(time.monotonic() - started)
            if response.status != 200:
                self.problems.append(f"{page.split('?')[0]}: {response.status}")
            elif json.loads(body) != self.expected[page]:
                self.wrong.append(page.split("?")[0])
            time.sleep(random.uniform(0.05, 0.3))
        connection.close()


def alone(person: Person) -> dict[str, object]:
    found = {}
    for page in PAGES:
        status, body = person.call("GET", page)
        if status != 200:
            raise Stop(f"{page} answers {status}")
        found[page] = body
    return found


def share(times: list[float], part: float) -> float:
    return sorted(times)[min(len(times) - 1, int(len(times) * part))]


def main() -> int:
    if not PASSWORD:
        print("Set CHECK_PASSWORD first. See docs/STAGING_SETUP.md.")
        return 1
    try:
        people = [owner(email)[0] for email in (OWNER_A, OWNER_B)]
        expected = [alone(person) for person in people]
    except Stop as reason:
        print(f"Stopped early: {reason}")
        return 1
    differ = [page.split("?")[0] for page in PAGES if expected[0][page] != expected[1][page]]
    until = time.monotonic() + SECONDS
    clients = [Client(people[number % 2], expected[number % 2], until) for number in range(CLIENTS)]
    for client in clients:
        client.start()
    for client in clients:
        client.join()
    for person in people:
        person.call("POST", "/v1/auth/logout")

    print(f"{CLIENTS} clients for {SECONDS} seconds")
    print(f"{'page':28}{'answers':>8}{'middle':>9}{'95%':>9}{'slowest':>9}")
    everything = []
    for page in PAGES:
        times = [time for client in clients for time in client.times[page]]
        everything += times
        if times:
            shown = (share(times, 0.5), share(times, 0.95), max(times))
            print(f"{page.split('?')[0]:28}{len(times):>8}" + "".join(f"{value:>8.2f}s" for value in shown))
    problems = [problem for client in clients for problem in client.problems]
    wrong = [page for client in clients for page in client.wrong]
    slow = share(everything, 0.95) if everything else float("inf")
    print(f"{len(everything)} answers, {len(everything) / SECONDS:.0f} a second, 95% within {slow:.2f}s")
    results = {
        "the two organizations get different answers when they are alone": len(differ) >= 6,
        "every answer was the one of the client's own organization": bool(everything) and not wrong,
        "no request failed": not problems,
        f"95% of the answers came within {SLOW:g}s": slow <= SLOW,
    }
    for name, passed in results.items():
        print(f"{'ok  ' if passed else 'FAIL'}  {name}")
    for text in sorted({*wrong[:20], *problems[:20]}):
        print("     ", text)
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
