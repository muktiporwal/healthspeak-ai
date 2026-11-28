"""Security hardening, phase 1 (synthetic data only).

- The environment fails closed: only an explicit APP_ENV=development is "development".
- The development one-time-code echo can never switch on outside a local development demo.
- A live server refuses to start with unsafe settings.
- There is no public doctor sign-up.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from app.core.config import Settings, get_settings
from app.core.consent import CONSENT_VERSION
from app.core.enums import Role
from app.core.hardening import UnsafeProductionConfig, check_production
from app.services import sms_service

BACKEND = Path(__file__).resolve().parents[1]
PHONE = "9876500777"
SAFE = dict(database_url="postgresql+psycopg://u:strong@db/x", cors_origins="https://healthspeak.hospital.example")


def _req(client, path="/api/auth/password-reset/request"):
    return client.post(path, json={"identifier": PHONE})


def _set(monkeypatch, **values):
    s = get_settings()
    for name, value in values.items():
        monkeypatch.setattr(s, name, value)


# ---------- environment defaults fail closed ----------

def test_default_environment_is_production_not_development(monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)
    s = Settings(_env_file=None)
    assert s.app_env == "production" and s.is_development is False


@pytest.mark.parametrize("value,expected", [
    ("development", True), (" Development ", True), ("DEVELOPMENT", True),
    ("production", False), ("", False), ("prod", False), ("dev", False), ("staging", False),
    ("test", False), ("developmentx", False),
])
def test_only_an_explicit_development_value_counts_as_development(value, expected):
    assert Settings(_env_file=None, app_env=value).is_development is expected


def test_unconfigured_server_refuses_to_start(tmp_path):
    """No .env and no APP_ENV: importing the app must fail (it would otherwise hand out reset codes)."""
    env = {k: v for k, v in os.environ.items() if k not in ("APP_ENV", "DATABASE_URL", "CORS_ORIGINS", "SMS_PROVIDER")}
    env["HEALTHSPEAK_ENV_FILE"] = str(tmp_path / "missing.env")
    r = subprocess.run([sys.executable, "-c", "import app.main"], cwd=BACKEND, env=env,
                       capture_output=True, text=True, timeout=120)
    assert r.returncode != 0 and "Refusing to start in production" in r.stderr


def test_explicit_development_still_starts_for_the_local_demo(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "CORS_ORIGINS", "SMS_PROVIDER")}
    env["APP_ENV"] = "development"
    env["HEALTHSPEAK_ENV_FILE"] = str(tmp_path / "missing.env")
    r = subprocess.run([sys.executable, "-c", "import app.main"], cwd=BACKEND, env=env,
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr


# ---------- the development code echo ----------

def test_local_development_demo_still_shows_the_code(client, make_user, monkeypatch, capsys):
    _set(monkeypatch, app_env="development", sms_provider="console", dev_otp_echo=None,
         cors_origins="http://localhost:5173,http://127.0.0.1:5173")
    make_user(Role.PATIENT, phone=PHONE)
    assert sms_service.dev_echo_allowed() is True
    body = _req(client).json()
    assert re.fullmatch(r"\d{6}", body["dev_code"]) and "Development mode" in body["dev_notice"]


@pytest.mark.parametrize("env", ["production", "prod", "staging", "", "Production "])
def test_no_environment_other_than_development_ever_returns_or_logs_a_code(client, make_user, monkeypatch, caplog,
                                                                         capsys, env):
    """Reset and phone-change requests, console provider, any non-development value: no code anywhere."""
    make_user(Role.PATIENT, phone=PHONE)
    _set(monkeypatch, app_env=env, sms_provider="console", dev_otp_echo=True)  # even with the echo forced on
    assert sms_service.dev_echo_allowed() is False
    r = _req(client)
    assert r.status_code == 503 and "dev_code" not in r.text and "dev_notice" not in r.text
    out = capsys.readouterr()
    assert not re.search(r"\b\d{6}\b", out.out + out.err + caplog.text)


def test_real_provider_in_production_sends_the_code_only_by_sms(client, make_user, monkeypatch, caplog, capsys):
    sent = []
    monkeypatch.setattr(sms_service, "send_sms", lambda p, t: sent.append(t))
    make_user(Role.PATIENT, phone=PHONE)
    _set(monkeypatch, app_env="production", sms_provider="twilio", twilio_account_sid="ACtest",
         twilio_auth_token="t", twilio_from_number="+10000000000", dev_otp_echo=True)
    r = _req(client)
    assert r.status_code == 202
    code = re.search(r"\b(\d{6})\b", sent[-1]).group(1)
    out = capsys.readouterr()
    assert code not in r.text and code not in out.out + out.err + caplog.text


def test_development_on_a_public_address_never_shows_the_code(client, make_user, monkeypatch):
    """A copy accidentally left on APP_ENV=development but served to the public (non-local CORS origin)."""
    make_user(Role.PATIENT, phone=PHONE)
    _set(monkeypatch, app_env="development", sms_provider="console", dev_otp_echo=None,
         cors_origins="https://healthspeak.hospital.example")
    assert sms_service.dev_echo_allowed() is False
    assert "dev_code" not in _req(client).json()


def test_phone_change_request_never_returns_a_code_outside_the_local_demo(client, monkeypatch):
    r = client.post("/api/patients/register", json={
        "full_name": "Synthetic Phone", "phone": "9876500778", "date_of_birth": "1990-01-01", "gender": "other",
        "password": "Phone-Synthetic-1", "email": "p1@example.com",
        "consent": {"version": CONSENT_VERSION, "granted": True, "language": "en"}})
    assert r.status_code == 201
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    monkeypatch.setattr(sms_service, "send_sms", lambda p, t: None)
    _set(monkeypatch, app_env="staging", sms_provider="twilio", twilio_account_sid="ACtest",
         twilio_auth_token="t", twilio_from_number="+10000000000", dev_otp_echo=True)
    out = client.post("/api/patients/me/phone/request", headers=h, json={"phone": "9876500779"})
    assert out.status_code == 200 and out.json()["dev_code"] is None and out.json()["dev_notice"] is None


def test_dev_echo_can_still_be_switched_off_in_development(client, make_user, monkeypatch):
    make_user(Role.PATIENT, phone=PHONE)
    _set(monkeypatch, app_env="development", sms_provider="console", dev_otp_echo=False,
         cors_origins="http://localhost:5173")
    assert "dev_code" not in _req(client).json()


# ---------- production startup checks ----------

@pytest.mark.parametrize("override,problem", [
    ({"app_env": "prod"}, "APP_ENV is 'prod'"),
    ({"app_env": "staging"}, "APP_ENV is 'staging'"),
    ({"sms_provider": "carrier-pigeon"}, "SMS_PROVIDER"),
    ({"sms_provider": "twilio"}, "TWILIO_"),
    ({"dev_otp_echo": True}, "DEV_OTP_ECHO"),
    ({"cors_origins": "http://healthspeak.hospital.example"}, "https://"),
    ({"cors_origins": "*"}, "https://"),
    ({"cors_origins": "https://ok.example,http://other.example"}, "https://"),
])
def test_unsafe_live_settings_are_refused(override, problem):
    s = Settings(_env_file=None, **{"app_env": "production", **SAFE, **override})
    with pytest.raises(UnsafeProductionConfig, match=problem):
        check_production(s)


def test_settings_that_were_never_configured_are_refused():
    with pytest.raises(UnsafeProductionConfig, match="Refusing to start"):
        check_production(Settings(_env_file=None, app_env="production"))


@pytest.mark.parametrize("override", [
    {},
    {"sms_provider": "twilio", "twilio_account_sid": "AC1", "twilio_auth_token": "t", "twilio_from_number": "+1"},
    {"dev_otp_echo": False},
])
def test_safe_live_settings_are_accepted(override):
    check_production(Settings(_env_file=None, app_env="production", **SAFE, **override))


def test_development_skips_the_live_checks():
    check_production(Settings(_env_file=None, app_env="development"))


# ---------- no public doctor sign-up ----------

def test_doctor_registration_endpoint_is_gone(client):
    payload = {"full_name": "Dr Spam", "email": "spam@example.com", "phone": "9877700011", "password": "Spam-Pass-1234",
               "qualification": "MBBS", "specialization": "General", "registration_number": "SPAM/1",
               "registration_authority": "Council", "hospital_name": "H", "years_experience": 3}
    for _ in range(3):
        assert client.post("/api/doctors/register", json=payload).status_code in (404, 405)
    assert client.get("/api/admin/doctors").status_code == 401  # the review list itself stays admin-only


# ---------- end to end: knowing only a phone number is not enough; the real owner still can reset ----------

@pytest.mark.parametrize("env,provider", [("production", "twilio"), ("prod", "twilio"), ("", "console"),
                                          ("development", "console")])
def test_attacker_with_only_the_phone_number_cannot_take_over_but_the_owner_can(client, make_user, monkeypatch, env,
                                                                                provider):
    owner = make_user(Role.PATIENT, phone=PHONE)
    sms = []
    monkeypatch.setattr(sms_service, "send_sms", lambda p, t: sms.append((p, t)))
    # A live-style setup, or a development copy that is reachable from a public address (non-local CORS).
    _set(monkeypatch, app_env=env, sms_provider=provider, twilio_account_sid="ACtest", twilio_auth_token="t",
         twilio_from_number="+10000000000", dev_otp_echo=None, cors_origins="https://healthspeak.hospital.example",
         otp_resend_seconds=0)
    new_pw = "Attacker-Chosen-Pass-1"

    # ATTACKER: knows only the number. The request answers without any code ...
    asked = client.post("/api/auth/password-reset/request", json={"identifier": PHONE})
    assert "dev_code" not in asked.text and not re.search(r"\b\d{6}\b", asked.text)
    # ... guessing does not work (wrong codes are refused and burn the attempt limit) ...
    for guess in ("000000", "123456", "654321", "111111", "222222", "333333"):
        r = client.post("/api/auth/password-reset/confirm",
                        json={"identifier": PHONE, "code": guess, "new_password": new_pw})
        assert r.status_code == 400
    assert client.post("/api/auth/login", json={"identifier": PHONE, "password": new_pw}).status_code == 401

    # OWNER: a fresh code arrives by SMS only on their phone, and resetting with it works.
    if not sms:  # console provider outside development: nothing is ever sent, so there is nothing to take over
        assert asked.status_code == 503
        return
    client.post("/api/auth/password-reset/request", json={"identifier": PHONE})
    code = re.search(r"\b(\d{6})\b", sms[-1][1]).group(1)
    assert sms[-1][0] == owner.phone
    done = client.post("/api/auth/password-reset/confirm",
                       json={"identifier": PHONE, "code": code, "new_password": "Owner-Chosen-Pass-1"})
    assert done.status_code == 204
    assert client.post("/api/auth/login", json={"identifier": PHONE, "password": "Owner-Chosen-Pass-1"}).status_code == 200
