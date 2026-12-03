"""Application settings, read from environment variables or the repo-root .env file."""

import os
from functools import lru_cache
from pathlib import Path

from urllib.parse import urlparse

from pydantic_settings import BaseSettings, SettingsConfigDict

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}

# config.py -> core -> app -> backend -> repository root
REPO_ROOT = Path(__file__).resolve().parents[3]
# Optional: read settings from a different file (e.g. a separate, git-ignored ".env.demo"),
# so a demo/production run never needs edits to the development .env.
ENV_FILE = Path(os.environ["HEALTHSPEAK_ENV_FILE"]) if os.environ.get("HEALTHSPEAK_ENV_FILE") else REPO_ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",  # .env also holds POSTGRES_* values used only by Docker
    )

    app_name: str = "HealthSpeak AI API"
    app_version: str = "0.1.0"
    # Fail closed: only the exact value "development" turns on development behaviour (demo OTP echo,
    # API docs, relaxed startup checks). Unset, "prod", "staging" or a typo all count as production.
    app_env: str = "production"

    # Use 127.0.0.1, not "localhost": on Windows "localhost" tries IPv6 (::1) first,
    # Docker only publishes the port on IPv4, and the IPv6 attempt can hang.
    database_url: str = (
        "postgresql+psycopg://healthspeak:change-me-local-dev-password"
        "@127.0.0.1:5432/healthspeak"
    )
    # Seconds to wait when opening a database connection before failing.
    db_connect_timeout: int = 5

    # Comma-separated, e.g. "http://localhost:5173,http://127.0.0.1:5173"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # --- Authentication ---
    session_ttl_minutes: int = 480  # 8 hours, roughly one hospital shift
    # Wrong passwords before the ACCOUNT is locked (any source). Deliberately higher than
    # login_max_failed_per_source, so one attacker is stopped first and cannot lock other people out.
    login_max_failed_attempts: int = 10
    login_lockout_minutes: int = 15
    # Wrong passwords from ONE address for ONE account within login_lockout_minutes before that address is
    # refused (429) for that account. It never locks the account itself.
    login_max_failed_per_source: int = 5
    # --- Rate limits for public endpoints (per client address, per server process; 0 = unlimited) ---
    # Generous on purpose: many people can share one hospital network address. Tune for your site.
    rate_limit_enabled: bool = True
    login_per_ip_per_minute: int = 30
    register_per_ip_per_hour: int = 30
    password_reset_request_per_ip_per_hour: int = 15
    password_reset_confirm_per_ip_per_hour: int = 30
    # Chat messages per patient per minute (0 = unlimited). Emergency wording is never blocked.
    chat_messages_per_minute: int = 30
    # Extra reverse proxies whose X-Forwarded-For THIS app should read (0 = none). Uvicorn already handles a proxy
    # or tunnel running on the same PC (such as cloudflared); only set 1 for a proxy on another machine, or when
    # uvicorn runs with --no-proxy-headers. With the wrong value every visitor can look like the proxy and would
    # share one limit; with 0 behind a remote proxy the same happens.
    trusted_proxy_hops: int = 0
    # Country code added to bare 10-digit phone numbers ("9876543210" -> "+919876543210").
    default_phone_country_code: str = "91"

    # --- Password reset by one-time code (patients only) ---
    otp_ttl_minutes: int = 10
    otp_max_attempts: int = 5  # wrong tries before the code is locked
    otp_resend_seconds: int = 60  # minimum gap between codes for one account
    otp_max_per_hour: int = 5
    # How the code is delivered: "console" prints it in the API window (local demo only,
    # refused when APP_ENV=production) | "twilio" sends a real SMS.
    sms_provider: str = "console"
    twilio_account_sid: str | None = None
    twilio_auth_token: str | None = None
    twilio_from_number: str | None = None
    # Show the one-time code on screen so a laptop demo works without an SMS account.
    # None = automatic: ON only when APP_ENV=development AND SMS_PROVIDER=console AND every
    # CORS origin is this computer. It can never be on in any other setup, whatever this is set
    # to (and DEV_OTP_ECHO=true in production makes the server refuse to start).
    dev_otp_echo: bool | None = None

    # --- Chat assistant ---
    emergency_number: str = "112"  # shown in urgent-symptom guidance (India's unified number)
    dialogue_max_questions: int = 4  # follow-up questions before the assistant summarises

    # Password for the synthetic demo users created by `python -m app.seed`.
    seed_demo_password: str | None = None

    # Hospital's local time zone: queue days and doctor schedules use local wall-clock
    # time; everything is STORED in UTC.
    hospital_timezone: str = "Asia/Kolkata"

    # Database used by pytest. Defaults to DATABASE_URL with the name "<db>_test".
    test_database_url: str | None = None

    # --- Local AI: speech recognition + translation (Phase 5) ---
    ai_enabled: bool = True
    # Revisions are pinned so the code/weights used never change silently.
    # Speech recognition is Whisper Medium. Small is a fallback that must be chosen explicitly
    # (set BOTH values, or use start-demo.ps1 -Speech small); the app never switches by itself.
    asr_model_id: str = "openai/whisper-medium"
    asr_model_revision: str = "abdf7c39ab9d0397620ccaea8974cc764cd0953e"
    translation_model_id: str = "ai4bharat/indictrans2-indic-en-dist-200M"
    translation_model_revision: str = "d66a2122ad6d28184f3dc3797b652bd80ae3f65f"
    ai_device: str = "auto"  # auto | cpu | cuda
    # The API server never downloads models by itself; use `python -m app.ai.download_models`.
    ai_allow_download: bool = False
    # Experimental TF-IDF + Logistic Regression triage models (app/ml). Advisory; rules apply without them.
    ml_enabled: bool = True
    ml_artifacts_dir: str | None = None  # default: backend/app/ml/artifacts
    ffmpeg_path: str = "ffmpeg"

    # Uploaded audio. Default folder is OUTSIDE the project (and outside OneDrive):
    # %LOCALAPPDATA%\HealthSpeakAI\audio on Windows, ~/.local/share/healthspeak-ai/audio elsewhere.
    audio_storage_dir: str | None = None
    audio_max_bytes: int = 10 * 1024 * 1024
    audio_max_seconds: int = 120
    # Raw audio is deleted right after transcription unless this is true.
    audio_keep_after_processing: bool = False

    @property
    def login_failed_per_source_limit(self) -> int:
        """Wrong passwords from one address for one account before that address is refused.

        Always BELOW the account-lock threshold, whatever the two settings say, so a single address is stopped
        before it can lock the account for everyone else. 0 = this limit is off.
        """
        per_source, lock_at = self.login_max_failed_per_source, self.login_max_failed_attempts
        if per_source <= 0:
            return 0
        return per_source if per_source < lock_at else max(lock_at - 1, 0)

    @property
    def is_development(self) -> bool:
        """True only for an explicit APP_ENV=development. Everything else is treated as production."""
        return self.app_env.strip().lower() == "development"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def cors_origins_all_local(self) -> bool:
        """True when every allowed browser origin is this computer (localhost / loopback)."""
        origins = self.cors_origin_list
        return bool(origins) and all(urlparse(o).hostname in _LOCAL_HOSTS for o in origins)


@lru_cache
def get_settings() -> Settings:
    return Settings()
