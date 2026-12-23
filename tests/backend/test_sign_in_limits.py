"""Limits on password guessing: the counting with a clock we control, and the answers of the real API."""

import threading

import pytest
from app.errors import AppError
from app.settings import Settings
from app.sign_in_limits import PER_ADDRESS, PER_EMAIL, PER_EMAIL_AND_ADDRESS, WINDOW_SECONDS, SignInLimits

EMAIL = "person@example.com"
LOGIN = "/v1/auth/login"


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def limits(clock):
    return SignInLimits(clock)


def fail(limits, times: int, email: str = "{}@example.com", address: str = "203.0.113.{}") -> None:
    for number in range(times):
        limits.start(email.format(number), address.format(number))


def blocked(limits, email: str = EMAIL, address: str = "198.51.100.1") -> AppError:
    with pytest.raises(AppError) as error:
        limits.start(email, address)
    assert error.value.status_code == 429
    return error.value


def test_one_person_from_one_address(limits, clock):
    fail(limits, PER_EMAIL_AND_ADDRESS, EMAIL, "198.51.100.1")
    error = blocked(limits)
    assert error.detail == "Too many sign-in attempts. Please try again in 15 minutes."
    assert error.headers == {"Retry-After": "900"}
    limits.start(EMAIL, "198.51.100.2")  # the real person, somewhere else
    limits.start("colleague@example.com", "198.51.100.1")
    clock.now += WINDOW_SECONDS - 1
    assert blocked(limits).detail.endswith("in 1 minute.")
    clock.now += 1
    limits.start(EMAIL, "198.51.100.1")


def test_one_address_that_tries_many_people(limits):
    fail(limits, PER_ADDRESS, address="198.51.100.1")
    blocked(limits, "one-more@example.com")
    limits.start("one-more@example.com", "198.51.100.2")


def test_many_addresses_that_try_one_person(limits):
    fail(limits, PER_EMAIL, EMAIL)
    blocked(limits)
    limits.start("colleague@example.com", "198.51.100.1")


def test_ipv6_addresses_of_one_network_count_together(limits):
    fail(limits, PER_EMAIL_AND_ADDRESS, EMAIL, "2001:db8:1:2::{}")
    blocked(limits, address="2001:db8:1:2:ffff::1")
    limits.start(EMAIL, "2001:db8:1:3::1")


def test_waiting_does_not_start_again_with_each_refusal(limits, clock):
    fail(limits, PER_EMAIL_AND_ADDRESS, EMAIL, "198.51.100.1")
    for _ in range(100):
        clock.now += WINDOW_SECONDS / 101
        blocked(limits)
    clock.now += WINDOW_SECONDS / 101 + 1
    limits.start(EMAIL, "198.51.100.1")


def test_success_clears_mistakes_but_not_the_count_of_the_address(limits):
    for _ in range(PER_ADDRESS // 4):
        fail(limits, 4, EMAIL, "198.51.100.1")
        limits.start(EMAIL, "198.51.100.1").succeeded()
    fail(limits, PER_ADDRESS % 4, address="198.51.100.1")
    blocked(limits, "victim@example.com")


def test_successes_and_outages_do_not_count(limits):
    for _ in range(PER_EMAIL * 2):
        limits.start(EMAIL, "198.51.100.1").succeeded()
        limits.start(EMAIL, "198.51.100.1").not_checked()


def test_old_counts_leave_memory(limits, clock):
    fail(limits, 200)
    clock.now += WINDOW_SECONDS + 1
    limits.start(EMAIL, "198.51.100.1")
    assert len(limits._attempts) == 3


def wrong(person, email: str = EMAIL, **headers: str):
    return person.post(LOGIN, json={"email": email, "password": "wrong"}, headers=headers)


def test_sixth_attempt_is_refused_even_with_the_right_password(browser, provider):
    person = browser()
    assert [wrong(person).status_code for _ in range(6)] == [401] * 5 + [429]
    response = person.post(LOGIN, json={"email": EMAIL.upper(), "password": f"correct {EMAIL}"})
    assert response.status_code == 429
    assert list(response.json()) == ["detail"]
    assert response.headers["retry-after"].isdigit()
    assert "set-cookie" not in response.headers
    assert len(provider.asked) == 5, "Supabase is not asked"


def test_unknown_email_is_limited_in_the_same_way(browser, provider):
    assert [wrong(browser(), provider.unknown).status_code for _ in range(6)] == [401] * 5 + [429]


def test_attempts_at_the_same_moment(browser, provider, monkeypatch):
    """All of them wait inside the password check, so none has failed yet when the others start."""
    barrier = threading.Barrier(5)

    def verify_password(*_) -> None:
        barrier.wait(10)

    monkeypatch.setattr(provider, "verify_password", verify_password)
    statuses = []
    threads = [threading.Thread(target=lambda: statuses.append(wrong(browser()).status_code)) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    assert sorted(statuses) == [401] * 5 + [429] * 7


def test_outage_does_not_use_up_attempts(browser, provider):
    provider.down = True
    assert {wrong(browser()).status_code for _ in range(10)} == {503}
    provider.down = False
    browser().sign_in(EMAIL)


def with_header(api, name: str | None) -> None:
    settings: Settings = api.state.settings
    api.state.settings = settings.model_copy(update={"client_ip_header": name})


def test_address_comes_from_the_header_of_the_proxy(api, browser, provider):
    with_header(api, "CF-Connecting-IP")
    for _ in range(5):
        assert wrong(browser(), **{"CF-Connecting-IP": "203.0.113.7"}).status_code == 401
    # Whatever the visitor adds changes nothing.
    faked = {"CF-Connecting-IP": "203.0.113.7", "X-Forwarded-For": "192.0.2.1", "True-Client-IP": "192.0.2.2"}
    assert wrong(browser(), **faked).status_code == 429
    assert wrong(browser(), **{"CF-Connecting-IP": "203.0.113.8"}).status_code == 401
    assert provider.asked[-1] == (EMAIL, "203.0.113.8")


def test_header_is_ignored_when_it_is_not_set_up(browser, provider):
    statuses = [wrong(browser(), **{"CF-Connecting-IP": f"203.0.113.{n}"}).status_code for n in range(6)]
    assert statuses == [401] * 5 + [429]
    assert provider.asked[0] == (EMAIL, None)


@pytest.mark.parametrize("value", [None, "", "not-an-address", "203.0.113.7, 192.0.2.1"])
def test_unreadable_header_falls_back_to_the_connection(api, browser, caplog, value):
    with_header(api, "CF-Connecting-IP")
    headers = {} if value is None else {"CF-Connecting-IP": value}
    assert [wrong(browser(), **headers).status_code for _ in range(6)] == [401] * 5 + [429]
    assert "Check CLIENT_IP_HEADER" in caplog.text
    assert EMAIL not in caplog.text
