"""Security hardening, phase 2: rate limiting of public endpoints, and lockout that cannot be abused (synthetic data).

The shared fixture switches the limiter OFF for the rest of the test suite; the tests here switch it ON.
"""

import logging

import pytest
from sqlalchemy import func, select

from app.core.config import Settings, get_settings
from app.core.consent import CONSENT_VERSION
from app.core.enums import Role
from app.core.ratelimit import SlidingWindowLimiter
from app.database.models import AuditEvent, User
from tests.conftest import TEST_PASSWORD

EMAIL = "limits@example.com"


@pytest.fixture
def limits_on(monkeypatch):
    s = get_settings()
    for name, value in dict(rate_limit_enabled=True, trusted_proxy_hops=0, login_per_ip_per_minute=1000,
                            login_max_failed_per_source=1000, login_max_failed_attempts=1000,
                            register_per_ip_per_hour=1000, password_reset_request_per_ip_per_hour=1000,
                            password_reset_confirm_per_ip_per_hour=1000).items():
        monkeypatch.setattr(s, name, value)
    return s


def _login(client, ident=EMAIL, password=TEST_PASSWORD, ip=None):
    headers = {"X-Forwarded-For": ip} if ip else {}
    return client.post("/api/auth/login", json={"identifier": ident, "password": password}, headers=headers)


# ---------- the limiter itself ----------

def test_window_allows_the_limit_then_blocks_then_recovers():
    now = [1000.0]
    lim = SlidingWindowLimiter(clock=lambda: now[0])
    key = ("t", "a")
    assert [lim.check_and_hit(key, 3, 60) for _ in range(3)] == [0, 0, 0]
    wait = lim.check_and_hit(key, 3, 60)
    assert 1 <= wait <= 61
    assert lim.check_and_hit(("t", "other"), 3, 60) == 0  # another key is unaffected
    now[0] += 61
    assert lim.check_and_hit(key, 3, 60) == 0  # the window moved on


def test_checking_does_not_count_and_clear_forgets():
    lim = SlidingWindowLimiter(clock=lambda: 1.0)
    key = ("t", "a")
    for _ in range(10):
        assert lim.retry_after(key, 1, 60) == 0
    lim.hit(key, 60)
    assert lim.retry_after(key, 1, 60) > 0
    lim.clear(key)
    assert lim.retry_after(key, 1, 60) == 0


def test_memory_is_bounded_when_keys_are_invented():
    lim = SlidingWindowLimiter(clock=lambda: 1.0, max_keys=100)
    for i in range(5000):
        lim.hit(("t", f"ip-{i}"), 60)
    assert len(lim._hits) <= 100


def test_defaults_are_sane_and_fail_closed():
    s = Settings(_env_file=None)
    assert s.rate_limit_enabled is True and s.trusted_proxy_hops == 0
    assert 0 < s.login_max_failed_per_source < s.login_max_failed_attempts  # one address is stopped first
    assert all(v > 0 for v in (s.login_per_ip_per_minute, s.register_per_ip_per_hour,
                               s.password_reset_request_per_ip_per_hour, s.password_reset_confirm_per_ip_per_hour))


# ---------- login ----------

def test_login_is_limited_per_address(client, limits_on, monkeypatch):
    monkeypatch.setattr(limits_on, "login_per_ip_per_minute", 3)
    codes = [_login(client, f"nobody{i}@example.com").status_code for i in range(5)]
    assert codes == [401, 401, 401, 429, 429]
    r = _login(client, "nobody9@example.com")
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1
    assert r.json() == {"detail": "Too many attempts. Please wait a few minutes and try again."}  # says nothing about accounts


def test_blocked_requests_write_nothing_to_the_database_or_logs(client, make_user, limits_on, monkeypatch, db, caplog):
    make_user(Role.PATIENT, email=EMAIL)
    monkeypatch.setattr(limits_on, "login_per_ip_per_minute", 1)
    _login(client)
    before = db.scalar(select(func.count()).select_from(AuditEvent))
    with caplog.at_level(logging.DEBUG):
        r = _login(client, EMAIL)
    assert r.status_code == 429
    assert db.scalar(select(func.count()).select_from(AuditEvent)) == before
    assert EMAIL not in caplog.text and "testclient" not in caplog.text  # no address or account in the log


def test_one_address_is_stopped_for_that_account_even_with_the_right_password(client, make_user, limits_on,
                                                                              monkeypatch):
    make_user(Role.PATIENT, email=EMAIL)
    make_user(Role.PATIENT, email="other@example.com")
    monkeypatch.setattr(limits_on, "login_max_failed_per_source", 3)
    assert [_login(client, password="wrong").status_code for _ in range(3)] == [401, 401, 401]
    assert _login(client).status_code == 429  # refused before any password is even checked
    assert _login(client, "other@example.com").status_code == 200  # a different account is unaffected


def test_changing_how_the_number_is_written_does_not_get_a_fresh_allowance(client, make_user, limits_on, monkeypatch):
    make_user(Role.PATIENT, phone="9876500321")
    monkeypatch.setattr(limits_on, "login_max_failed_per_source", 2)
    for spelling in ("9876500321", "+91 98765 00321"):
        assert _login(client, spelling, "wrong").status_code == 401
    for spelling in ("9876500321", "+919876500321", "98765-00321"):
        assert _login(client, spelling).status_code == 429


def test_an_attacker_cannot_lock_the_owner_out(client, make_user, limits_on, monkeypatch, db):
    """M5: the attacker's address is stopped long before the account lock; the owner (another address) still logs in."""
    user = make_user(Role.DOCTOR, email=EMAIL)
    monkeypatch.setattr(limits_on, "trusted_proxy_hops", 1)
    monkeypatch.setattr(limits_on, "login_max_failed_per_source", 3)
    monkeypatch.setattr(limits_on, "login_max_failed_attempts", 10)
    attacker = [_login(client, password="wrong", ip="203.0.113.9").status_code for _ in range(20)]
    assert attacker.count(401) == 3 and attacker.count(429) == 17  # the 4th attempt on, nothing reaches the account
    db.refresh(user)
    assert user.locked_until is None and user.failed_login_count == 3
    assert _login(client, ip="198.51.100.7").status_code == 200  # the real owner is not locked out


def test_guessing_from_many_addresses_still_locks_the_account(client, make_user, limits_on, monkeypatch, db):
    user = make_user(Role.PATIENT, email=EMAIL)
    monkeypatch.setattr(limits_on, "trusted_proxy_hops", 1)
    monkeypatch.setattr(limits_on, "login_max_failed_per_source", 3)
    monkeypatch.setattr(limits_on, "login_max_failed_attempts", 6)
    for i in range(6):
        assert _login(client, password="wrong", ip=f"203.0.113.{i}").status_code == 401
    db.refresh(user)
    assert user.locked_until is not None
    assert _login(client, ip="198.51.100.7").status_code == 401  # locked for everyone, as before


def test_one_address_is_always_stopped_before_the_account_lock_even_with_an_old_setting(client, make_user, limits_on,
                                                                                         monkeypatch, db):
    """A .env that still says LOGIN_MAX_FAILED_ATTEMPTS=5 must not bring back lockout abuse."""
    user = make_user(Role.PATIENT, email=EMAIL)
    monkeypatch.setattr(limits_on, "login_max_failed_attempts", 5)
    monkeypatch.setattr(limits_on, "login_max_failed_per_source", 5)
    assert limits_on.login_failed_per_source_limit == 4
    assert [_login(client, password="wrong").status_code for _ in range(8)] == [401] * 4 + [429] * 4
    db.refresh(user)
    assert user.locked_until is None
    assert _login(client, ip="198.51.100.7").status_code in (200, 429)  # (same address in this test client)


def test_the_per_address_limit_can_be_switched_off_separately(limits_on, monkeypatch):
    monkeypatch.setattr(limits_on, "login_max_failed_per_source", 0)
    assert limits_on.login_failed_per_source_limit == 0


def test_a_correct_login_resets_the_failure_count_for_that_address(client, make_user, limits_on, monkeypatch):
    make_user(Role.PATIENT, email=EMAIL)
    monkeypatch.setattr(limits_on, "login_max_failed_per_source", 3)
    for _ in range(2):
        assert _login(client, password="wrong").status_code == 401
    assert _login(client).status_code == 200
    for _ in range(2):
        assert _login(client, password="wrong").status_code == 401  # not 429: the earlier failures were cleared


# ---------- who is "the address"? ----------

def test_the_app_ignores_forwarded_header_unless_a_proxy_is_declared(client, limits_on, monkeypatch):
    monkeypatch.setattr(limits_on, "login_per_ip_per_minute", 2)
    codes = [_login(client, f"x{i}@example.com", ip=f"203.0.113.{i}").status_code for i in range(4)]
    assert codes == [401, 401, 429, 429]  # inventing a new address in every request does not help


def test_with_a_proxy_only_the_address_it_added_counts(client, limits_on, monkeypatch):
    monkeypatch.setattr(limits_on, "trusted_proxy_hops", 1)
    monkeypatch.setattr(limits_on, "login_per_ip_per_minute", 2)
    # The client forges the front of the header; the proxy appends the real address at the end.
    codes = [_login(client, f"x{i}@example.com", ip=f"forged-{i}, 203.0.113.50").status_code for i in range(4)]
    assert codes == [401, 401, 429, 429]
    assert _login(client, "y@example.com", ip="forged, 203.0.113.51").status_code == 401  # a different real client


# ---------- password reset and sign-up ----------

def test_password_reset_request_is_limited_per_address(client, limits_on, monkeypatch):
    monkeypatch.setattr(limits_on, "password_reset_request_per_ip_per_hour", 2)
    codes = [client.post("/api/auth/password-reset/request", json={"identifier": f"98765001{i:02d}"}).status_code
             for i in range(4)]
    assert codes[2:] == [429, 429] and 429 not in codes[:2]


def test_password_reset_confirm_is_limited_per_address(client, limits_on, monkeypatch):
    monkeypatch.setattr(limits_on, "password_reset_confirm_per_ip_per_hour", 3)
    body = {"identifier": "9876500999", "code": "000000", "new_password": "Some-New-Pass-1"}
    codes = [client.post("/api/auth/password-reset/confirm", json=body).status_code for _ in range(5)]
    assert codes == [400, 400, 400, 429, 429]


def test_patient_registration_is_limited_per_address(client, limits_on, monkeypatch, db):
    monkeypatch.setattr(limits_on, "register_per_ip_per_hour", 2)

    def register(i):
        return client.post("/api/patients/register", json={
            "full_name": f"Synthetic Limit {i}", "phone": f"98765004{i:02d}", "date_of_birth": "1990-01-01",
            "gender": "other", "password": "Limit-Synthetic-1",
            "consent": {"version": CONSENT_VERSION, "granted": True, "language": "en"}}).status_code
    assert [register(i) for i in range(4)] == [201, 201, 429, 429]
    assert db.scalar(select(func.count()).select_from(User)) == 2  # the blocked attempts created nothing


def test_switching_the_limiter_off_is_possible_for_a_test_lab(client, limits_on, monkeypatch):
    monkeypatch.setattr(limits_on, "rate_limit_enabled", False)
    monkeypatch.setattr(limits_on, "login_per_ip_per_minute", 1)
    assert [_login(client, f"z{i}@example.com").status_code for i in range(4)] == [401] * 4
