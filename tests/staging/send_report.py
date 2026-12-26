"""Sends one issue report that says it is a test, as an invented member. It is a real email to the product owner."""

import sys
import uuid
from datetime import UTC, datetime

from check import OWNER_A, PASSWORD, owner


def main() -> int:
    if not PASSWORD:
        print("Set CHECK_PASSWORD first. See docs/STAGING_SETUP.md.")
        return 1
    person, _ = owner(OWNER_A)
    reference = str(uuid.uuid4())
    status, body = person.call(
        "POST",
        "/v1/issues",
        {
            "reference": reference,
            "kind": "other",
            "message": "Delivery test of Report an issue. No answer is needed.\n"
            "These invented details must not arrive: someone@example.com, 050 123 4567",
            "page": "/analytics",
            "build": "unknown",
            "viewport": "1280x800",
            "occurred_at": datetime.now(UTC).isoformat(),
        },
    )
    person.call("POST", "/v1/auth/logout")
    print(f"{'ok  ' if status == 202 else 'FAIL'}  reference {reference}: {status} {body if status != 202 else ''}")
    return 0 if status == 202 else 1


if __name__ == "__main__":
    sys.exit(main())
