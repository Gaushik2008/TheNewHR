"""Runtime configuration. All values come from the environment with safe local defaults."""
from __future__ import annotations

import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, "1" if default else "0").lower() in {"1", "true", "yes"}


class Settings:
    """Small settings object so tests can override values with environment variables."""

    @property
    def db_url(self) -> str:
        url = os.getenv("THENEWHR_DB_URL")
        if url:
            return url
        db_path = os.getenv("THENEWHR_DB", str(BASE_DIR / "thenewhr_v2.sqlite"))
        if db_path == ":memory:":
            return "sqlite:///:memory:"
        return "sqlite:///" + db_path

    @property
    def jwt_secret(self) -> str:
        secret = os.getenv("THENEWHR_JWT_SECRET")
        if secret:
            return secret
        # Local development only: a stable per-install secret kept out of the repository.
        path = BASE_DIR / ".thenewhr_secret"
        if path.exists():
            return path.read_text().strip()
        value = secrets.token_urlsafe(48)
        try:
            path.write_text(value)
            os.chmod(path, 0o600)
        except OSError:
            pass
        return value

    @property
    def token_ttl_hours(self) -> int:
        return int(os.getenv("THENEWHR_TOKEN_TTL_HOURS", "12"))

    @property
    def future_agi_observe(self) -> bool:
        return bool(os.getenv("FI_API_KEY") and os.getenv("FI_SECRET_KEY"))

    @property
    def smtp_enabled(self) -> bool:
        return bool(os.getenv("SMTP_HOST"))

    @property
    def llm_provider(self) -> str:
        return os.getenv("THENEWHR_LLM_PROVIDER", "deterministic").lower()

    @property
    def max_upload_bytes(self) -> int:
        return int(os.getenv("THENEWHR_MAX_UPLOAD_BYTES", str(5 * 1024 * 1024)))

    @property
    def max_resume_chars(self) -> int:
        return int(os.getenv("THENEWHR_MAX_RESUME_CHARS", "60000"))

    @property
    def retention_days(self) -> int:
        return int(os.getenv("THENEWHR_RETENTION_DAYS", "365"))

    @property
    def sandbox_timeout_seconds(self) -> float:
        return float(os.getenv("THENEWHR_SANDBOX_TIMEOUT", "5"))

    @property
    def sandbox_memory_mb(self) -> int:
        return int(os.getenv("THENEWHR_SANDBOX_MEMORY_MB", "256"))

    @property
    def frontend_dist(self) -> Path:
        return Path(os.getenv("THENEWHR_FRONTEND_DIST", str(BASE_DIR / "frontend" / "dist")))

    @property
    def demo_mode(self) -> bool:
        return _bool("THENEWHR_DEMO_MODE", True)


settings = Settings()
