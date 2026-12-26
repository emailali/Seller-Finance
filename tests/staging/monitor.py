"""Is the service up, are raw files deleted in time, and may search engines still read the public pages?

The workflow Monitor runs this every three hours, and opens an issue when something is wrong. It signs in nowhere and
changes nothing. A problem counts only if it is still there after three tries.
"""

import os
import sys
import time

from check import API, ORIGIN, SITE, seen_by_google

TRIES = 3
WAIT_SECONDS = float(os.environ.get("MONITOR_WAIT_SECONDS", "45"))


def problems() -> list[str]:
    found = []

    def expect(name: str, passed: bool, seen: object) -> None:
        if not passed:
            found.append(f"{name} (got {str(seen)[:120]})")

    status, _, _ = seen_by_google(f"{API}/ready")
    expect("The API and its database are ready", status == 200, status)
    status, _, _ = seen_by_google(f"{API}/health/cleanup")
    expect("Raw files are deleted in time", status == 200, status)
    status, _, robots = seen_by_google(f"{SITE}/robots.txt")
    # A service on Render's free plan answers "Disallow: /" while it sleeps.
    expect("Search engines may read the public pages", status == 200 and "Disallow: /" not in robots, status)
    status, headers, _ = seen_by_google(f"{SITE}/")
    expect("The public page can be indexed", (status, headers.get("x-robots-tag", "")) == (200, ""), status)
    status, _, _ = seen_by_google(f"{SITE}/sitemap.xml")
    expect("The sitemap answers", status == 200, status)
    status, headers, _ = seen_by_google(f"{ORIGIN}/")
    expect("The app answers and stays out of search", status == 200 and "x-robots-tag" in headers, status)
    return found


def main() -> int:
    for attempt in range(1, TRIES + 1):
        found = problems()
        if not found:
            print("All good")
            return 0
        if attempt < TRIES:
            time.sleep(WAIT_SECONDS)
    print("\n".join(f"- {problem}" for problem in found))
    return 1


if __name__ == "__main__":
    sys.exit(main())
