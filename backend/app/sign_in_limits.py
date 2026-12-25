"""Slows down password guessing.

Every attempt counts from the moment it starts, so many at once cannot slip through together. A successful one is taken
back. The counts are in memory: they start again with the process, and two processes would each keep their own. Run one
process until they move to a shared store.
"""

import logging
import math
import threading
import time
from collections.abc import Callable
from ipaddress import IPv6Address, ip_address, ip_network

from fastapi import Request

from app.errors import AppError

logger = logging.getLogger(__name__)

WINDOW_SECONDS = 15 * 60
# One person's typing mistakes, one address that tries many people, and many addresses that try one person.
PER_EMAIL_AND_ADDRESS = 5
PER_ADDRESS = 30
PER_EMAIL = 50
_SWEEP_SECONDS = 60

Key = tuple[str, ...]


class SignInLimits:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._attempts: dict[Key, list[float]] = {}
        self._next_sweep = 0.0

    def start(self, email: str, address: str) -> "Attempt":
        """Counts the attempt, or refuses it with 429. A refused attempt does not make the wait longer."""
        network = network_of(address)
        limits: dict[Key, int] = {
            ("pair", email, network): PER_EMAIL_AND_ADDRESS,
            ("address", network): PER_ADDRESS,
            ("email", email): PER_EMAIL,
        }
        with self._lock:
            now = self._clock()
            self._sweep(now)
            waits = []
            for key, limit in limits.items():
                recent = [moment for moment in self._attempts.get(key, []) if moment > now - WINDOW_SECONDS]
                if len(recent) >= limit:
                    logger.warning("Sign-in refused: too many attempts per %s", key[0])
                    waits.append(recent[-limit] + WINDOW_SECONDS - now)
            if waits:
                raise _too_many(max(waits))
            for key in limits:
                self._attempts.setdefault(key, []).append(now)
        return Attempt(self, tuple(limits), now)

    def take_back(self, keys: tuple[Key, ...], moment: float) -> None:
        with self._lock:
            for key in keys:
                moments = self._attempts.get(key, [])
                if moment in moments:
                    moments.remove(moment)

    def forget(self, key: Key) -> None:
        with self._lock:
            self._attempts.pop(key, None)

    def _sweep(self, now: float) -> None:
        if now < self._next_sweep:
            return
        self._next_sweep = now + _SWEEP_SECONDS
        old = [key for key, moments in self._attempts.items() if not moments or moments[-1] <= now - WINDOW_SECONDS]
        for key in old:
            del self._attempts[key]


class Attempt:
    def __init__(self, limits: SignInLimits, keys: tuple[Key, ...], moment: float) -> None:
        self._limits = limits
        self._keys = keys
        self._moment = moment

    def succeeded(self) -> None:
        """Also clears this person's earlier mistakes from this address. The wider counts keep theirs, so somebody with
        an account of their own cannot use it to keep guessing at others."""
        self._limits.take_back(self._keys, self._moment)
        self._limits.forget(self._keys[0])

    def not_checked(self) -> None:
        """The password was never compared, for example during an outage."""
        self._limits.take_back(self._keys, self._moment)


def _too_many(seconds: float) -> AppError:
    minutes = max(1, math.ceil(seconds / 60))
    unit = "minute" if minutes == 1 else "minutes"
    return AppError(
        f"Too many sign-in attempts. Please try again in {minutes} {unit}.",
        429,
        {"Retry-After": str(max(1, math.ceil(seconds)))},
    )


def network_of(address: str) -> str:
    """One home or server often has a whole /64 of IPv6 addresses, so those count as one."""
    try:
        parsed = ip_address(address)
    except ValueError:
        return address
    return str(ip_network((parsed, 64), strict=False)) if isinstance(parsed, IPv6Address) else str(parsed)


def client_address(request: Request, header: str | None) -> str:
    """The person's address. Behind a proxy, the connection comes from the proxy, which names the person in `header`."""
    if header:
        given = request.headers.getlist(header)
        try:
            if len(given) == 1:
                parsed = ip_address(given[0].strip())
                return str(getattr(parsed, "ipv4_mapped", None) or parsed)
        except ValueError:
            pass
        logger.warning("The client address header is missing or is not one address. Check CLIENT_IP_HEADER")
    return request.client.host if request.client else "unknown"
