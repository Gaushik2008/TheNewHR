"""Runtime configuration. All values come from the environment with safe local defaults."""
from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, "1" if default else "0").lower() in {"1", "true", "yes"}


def _load_env_file(path: Path) -> None:
    """Read KEY=VALUE lines from a local, git-ignored .env file. Existing environment variables win.

    This is how API keys reach the process without being typed into a shell history or committed.
    """
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return
    for line in lines:
        key, sep, value = line.strip().partition("=")
        if sep and key and not key.startswith("#") and key.strip() not in os.environ:
            os.environ[key.strip()] = value.strip().strip('"').strip("'")


if os.getenv("THENEWHR_SKIP_ENV_FILE") != "1":
    _load_env_file(BASE_DIR / ".env")


def _json_env(name: str, default: dict) -> dict:
    try:
        value = json.loads(os.environ[name])
        return value if isinstance(value, dict) else default
    except (KeyError, ValueError):
        return default


class Settings:
    """Small settings object so tests can override values with environment variables."""

    @property
    def db_url(self) -> str:
        url = os.getenv("THENEWHR_DB_URL")
        if url:
            # Managed PostgreSQL services return standard URLs; use the installed psycopg 3 driver.
            if url.startswith("postgres://"):
                return "postgresql+psycopg://" + url.removeprefix("postgres://")
            if url.startswith("postgresql://"):
                return "postgresql+psycopg://" + url.removeprefix("postgresql://")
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
        hours = int(os.getenv("THENEWHR_TOKEN_TTL_HOURS", "12"))
        return min(hours, 2) if self.public_demo else hours  # shared demo sessions expire quickly

    @property
    def public_demo(self) -> bool:
        """A deployment that holds synthetic data only and lets visitors in without an account."""
        return _bool("THENEWHR_PUBLIC_DEMO")

    @property
    def rate_limit_per_minute(self) -> int:
        """Requests per client address per minute. 0 turns the limit off (local development)."""
        return max(0, int(os.getenv("THENEWHR_RATE_LIMIT_PER_MINUTE", "0")))

    @property
    def llm_daily_calls(self) -> int:
        """Hosted-model calls allowed per day for the whole deployment. 0 means no cap."""
        return max(0, int(os.getenv("THENEWHR_LLM_DAILY_CALLS", "0")))

    # --- Durable usage protection (Phase 3) ---------------------------------
    # Resource caps default to OFF on a normal/local deployment so existing flows
    # and the test suite are unchanged. A public demonstration gets conservative
    # built-in ceilings even when an operator does not set every variable; an
    # explicit environment value always wins.
    def _cap(self, name: str, public_default: int, normal_default: int = 0) -> int:
        raw = os.getenv(name)
        if raw is not None and raw.strip() != "":
            try:
                return max(0, int(raw))
            except ValueError:
                pass
        return public_default if self.public_demo else normal_default

    @property
    def usage_day_reset_hour(self) -> int:
        """UTC hour at which daily usage buckets roll over (0-23)."""
        try:
            return max(0, min(23, int(os.getenv("THENEWHR_USAGE_DAY_RESET_HOUR", "0"))))
        except ValueError:
            return 0

    @property
    def session_rate_per_minute(self) -> int:
        """Requests per authenticated account per minute (stable across re-login)."""
        return self._cap("THENEWHR_SESSION_RATE_PER_MINUTE", 240)

    @property
    def tenant_daily_model_calls(self) -> int:
        return self._cap("THENEWHR_TENANT_DAILY_MODEL_CALLS", 300)

    @property
    def global_daily_tokens(self) -> int:
        return self._cap("THENEWHR_GLOBAL_DAILY_TOKENS", 0)

    @property
    def tenant_daily_tokens(self) -> int:
        return self._cap("THENEWHR_TENANT_DAILY_TOKENS", 0)

    @property
    def max_concurrent_model_calls(self) -> int:
        return self._cap("THENEWHR_MAX_CONCURRENT_MODEL", 4)

    @property
    def assessment_daily_limit(self) -> int:
        """Assessment papers one workspace may generate per day."""
        return self._cap("THENEWHR_ASSESSMENT_DAILY", 40)

    @property
    def upload_daily_limit(self) -> int:
        """File uploads one workspace may make per day."""
        return self._cap("THENEWHR_UPLOAD_DAILY", 200)

    @property
    def upload_bytes_daily_limit(self) -> int:
        """Total uploaded bytes one workspace may accept per day."""
        return self._cap("THENEWHR_UPLOAD_BYTES_DAILY", 200 * 1024 * 1024)

    @property
    def max_active_campaigns(self) -> int:
        """Non-terminal campaigns allowed in one workspace at a time."""
        return self._cap("THENEWHR_MAX_ACTIVE_CAMPAIGNS", 12)

    @property
    def demo_workspace_ttl_hours(self) -> int:
        try:
            return max(1, int(os.getenv("THENEWHR_DEMO_WORKSPACE_TTL_HOURS", "24")))
        except ValueError:
            return 24

    @property
    def demo_workspaces_per_ip_hour(self) -> int:
        """How many isolated workspaces one address may create per hour (anti-abuse)."""
        return self._cap("THENEWHR_DEMO_WORKSPACES_PER_IP_HOUR", 20)

    @property
    def demo_seed_enabled(self) -> bool:
        return _bool("THENEWHR_DEMO_SEED", True)

    @property
    def hosted_kill_switch(self) -> bool:
        """Emergency stop for hosted inference, from the environment (operator controlled)."""
        return _bool("THENEWHR_LLM_KILL_SWITCH", False)

    @property
    def future_agi_observe(self) -> bool:
        return bool(os.getenv("FI_API_KEY") and os.getenv("FI_SECRET_KEY"))

    @property
    def smtp_enabled(self) -> bool:
        return bool(os.getenv("SMTP_HOST"))

    @property
    def smtp_host(self) -> str:
        return os.getenv("SMTP_HOST", "")

    @property
    def smtp_port(self) -> int:
        return int(os.getenv("SMTP_PORT", "465"))

    @property
    def smtp_user(self) -> str:
        return os.getenv("SMTP_USER", "recruiter@thenewhr.local")

    @property
    def smtp_password(self) -> str:
        return os.getenv("SMTP_PASSWORD", "")

    @property
    def llm_provider(self) -> str:
        return os.getenv("THENEWHR_LLM_PROVIDER", "deterministic").lower()

    @property
    def llm_chain(self) -> list[str]:
        raw = os.getenv("THENEWHR_LLM_PROVIDER", "deterministic").lower()
        return [part.strip() for part in raw.split(",") if part.strip()]

    @property
    def llm_timeout_seconds(self) -> float:
        return float(os.getenv("THENEWHR_LLM_TIMEOUT", "60"))

    @property
    def llm_retries(self) -> int:
        """Extra attempts per provider after a failure, 0 to 3."""
        try:
            return max(0, min(3, int(os.getenv("THENEWHR_LLM_RETRIES", "1"))))
        except ValueError:
            return 1

    @property
    def llm_max_tokens(self) -> int:
        return int(os.getenv("THENEWHR_LLM_MAX_TOKENS", "1200"))

    @property
    def llm_temperature(self) -> float:
        return float(os.getenv("THENEWHR_LLM_TEMPERATURE", "0.2"))

    @property
    def llm_cost_input_per_million(self) -> float:
        return float(os.getenv("THENEWHR_LLM_COST_INPUT_PER_MILLION", "0"))

    @property
    def llm_cost_output_per_million(self) -> float:
        return float(os.getenv("THENEWHR_LLM_COST_OUTPUT_PER_MILLION", "0"))

    @property
    def ollama_base_url(self) -> str:
        return os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")

    @property
    def ollama_model(self) -> str:
        return os.getenv("OLLAMA_MODEL", "qwen3.5:4b")

    @property
    def nim_api_key(self) -> str:
        return os.getenv("NVIDIA_NIM_API_KEY") or os.getenv("NVIDIA_API_KEY") or ""

    @property
    def nim_base_url(self) -> str:
        return os.getenv("NVIDIA_NIM_BASE_URL", "https://integrate.api.nvidia.com/v1").rstrip("/")

    @property
    def nim_model(self) -> str:
        """Primary hosted model: complex reasoning."""
        return os.getenv("NVIDIA_NIM_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b")

    @property
    def nim_model_secondary(self) -> str:
        """Independent verification and failover."""
        return os.getenv("NVIDIA_NIM_MODEL_SECONDARY", "nvidia/nemotron-3.5-lightning-30b-a3b")

    @property
    def nim_model_fast(self) -> str:
        """Routine, low-complexity tasks only."""
        return os.getenv("NVIDIA_NIM_MODEL_FAST", "nvidia/nemotron-3.5-lightning-30b-a3b")

    def nim_extra_body(self, role: str) -> dict:
        """Extra request fields per model role (reasoning settings). Override with NVIDIA_NIM_EXTRA_<ROLE> as JSON.

        Defaults use only the field verified by real requests on 2026-12-25 for the default models
        (thinking on for primary and secondary, off for fast). Set the override to {} for a model without it.
        """
        defaults = {
            "primary": {"chat_template_kwargs": {"enable_thinking": True}},
            "secondary": {"chat_template_kwargs": {"enable_thinking": True}},
            "fast": {"chat_template_kwargs": {"enable_thinking": False}},
        }
        return _json_env(f"NVIDIA_NIM_EXTRA_{role.upper()}", defaults.get(role, {}))

    @property
    def nim_requests_per_minute(self) -> int:
        """Client-side ceiling for one API key. Keys are never rotated to get around a limit."""
        try:
            return max(1, int(os.getenv("NVIDIA_NIM_RPM", "30")))
        except ValueError:
            return 30

    @property
    def github_token(self) -> str:
        return os.getenv("GITHUB_TOKEN", "")

    @property
    def github_timeout_seconds(self) -> float:
        return float(os.getenv("GITHUB_TIMEOUT", "10"))

    @property
    def judge_url(self) -> str:
        """Base URL of the dedicated judge worker. When set, this process never executes candidate code."""
        return os.getenv("THENEWHR_JUDGE_URL", "").rstrip("/")

    @property
    def judge_token(self) -> str:
        return os.getenv("THENEWHR_JUDGE_TOKEN", "")

    @property
    def sandbox_policy(self) -> str:
        """strict (default): refuse to execute without verified isolation. permissive: local dev only."""
        return os.getenv("THENEWHR_SANDBOX_POLICY", "strict").lower()

    @property
    def sandbox_runtime(self) -> str:
        """auto | bwrap | docker | none."""
        return os.getenv("THENEWHR_SANDBOX_RUNTIME", "auto").lower()

    @property
    def coding_disabled(self) -> bool:
        """An explicitly disabled runtime without a remote judge (managed-host demo)."""
        return not self.judge_url and self.sandbox_runtime == "none"

    @property
    def sandbox_allow_unshare(self) -> bool:
        return _bool("THENEWHR_SANDBOX_ALLOW_UNSHARE", False)

    @property
    def gmail_access_token(self) -> str:
        return os.getenv("GMAIL_ACCESS_TOKEN", "") or os.getenv("GMAIL_API_TOKEN", "")

    @property
    def gmail_from(self) -> str:
        return os.getenv("GMAIL_FROM", "") or os.getenv("SMTP_USER", "recruiter@thenewhr.local")

    @property
    def gmail_api_base(self) -> str:
        return os.getenv("GMAIL_API_BASE", "https://gmail.googleapis.com/gmail/v1").rstrip("/")

    @property
    def graph_access_token(self) -> str:
        return os.getenv("GRAPH_ACCESS_TOKEN", "") or os.getenv("MICROSOFT_GRAPH_TOKEN", "")

    @property
    def graph_sender(self) -> str:
        return os.getenv("GRAPH_SENDER", "") or os.getenv("SMTP_USER", "")

    @property
    def graph_api_base(self) -> str:
        return os.getenv("GRAPH_API_BASE", "https://graph.microsoft.com/v1.0").rstrip("/")

    @property
    def imap_host(self) -> str:
        return os.getenv("IMAP_HOST", "")

    @property
    def imap_port(self) -> int:
        return int(os.getenv("IMAP_PORT", "993"))

    @property
    def imap_user(self) -> str:
        return os.getenv("IMAP_USER", "") or os.getenv("SMTP_USER", "")

    @property
    def imap_password(self) -> str:
        return os.getenv("IMAP_PASSWORD", "") or os.getenv("SMTP_PASSWORD", "")

    @property
    def imap_mailbox(self) -> str:
        return os.getenv("IMAP_MAILBOX", "INBOX")

    @property
    def imap_ssl(self) -> bool:
        return os.getenv("IMAP_SSL", "1").lower() in {"1", "true", "yes"}

    @property
    def email_webhook_secret(self) -> str:
        return os.getenv("EMAIL_WEBHOOK_SECRET", "")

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
        # Demo accounts are never seeded in production unless explicitly requested.
        return _bool("THENEWHR_DEMO_MODE", os.getenv("THENEWHR_ENV", "development").lower() != "production")


PUBLIC_DEMO_FORBIDDEN_ENV = (
    "SMTP_HOST", "SMTP_PASSWORD", "GMAIL_ACCESS_TOKEN", "GMAIL_API_TOKEN", "GRAPH_ACCESS_TOKEN",
    "MICROSOFT_GRAPH_TOKEN", "IMAP_HOST", "IMAP_PASSWORD", "EMAIL_WEBHOOK_SECRET",
)


def production_config_errors(env: dict | None = None) -> list[str]:
    """Reasons this configuration must not serve production traffic. Empty outside production."""
    env = os.environ if env is None else env
    if env.get("THENEWHR_ENV", "development").lower() != "production":
        return []
    errors = []
    secret = env.get("THENEWHR_JWT_SECRET", "")
    if len(secret) < 32 or secret.startswith("replace-with"):
        errors.append("THENEWHR_JWT_SECRET must be set to a random value of at least 32 characters.")
    if env.get("THENEWHR_DEMO_MODE", "0").lower() in {"1", "true", "yes"}:
        errors.append("THENEWHR_DEMO_MODE must be off: it seeds accounts with a published password.")
    if not env.get("THENEWHR_DB_URL", "").startswith(("postgresql+psycopg://", "postgresql://", "postgres://")):
        errors.append("THENEWHR_DB_URL must point to PostgreSQL.")
    if "thenewhr-local-only" in env.get("THENEWHR_DB_URL", ""):
        errors.append("The database password is the published local default.")
    # Restricted container hosts can explicitly disable candidate code execution entirely.
    # This never permits a local production runner or an insecure fallback.
    no_judge = not env.get("THENEWHR_JUDGE_URL")
    coding_disabled = env.get("THENEWHR_SANDBOX_RUNTIME", "auto").lower() == "none"
    if no_judge and not coding_disabled:
        errors.append("THENEWHR_JUDGE_URL must be set for a judge worker, or explicitly disable coding execution with THENEWHR_SANDBOX_RUNTIME=none.")
    if not no_judge or not coding_disabled:
        token = env.get("THENEWHR_JUDGE_TOKEN", "")
        if len(token) < 32 or "change-me" in token:
            errors.append("THENEWHR_JUDGE_TOKEN must be a random value of at least 32 characters.")
    bootstrap_password = env.get("THENEWHR_BOOTSTRAP_ADMIN_PASSWORD", "")
    if bootstrap_password and (len(bootstrap_password) < 16 or bootstrap_password == "demo1234"):
        errors.append("THENEWHR_BOOTSTRAP_ADMIN_PASSWORD must be a private password of at least 16 characters.")
    if env.get("THENEWHR_SANDBOX_POLICY", "strict").lower() != "strict":
        errors.append("THENEWHR_SANDBOX_POLICY must be strict.")
    if env.get("THENEWHR_PUBLIC_DEMO", "0").lower() in {"1", "true", "yes"}:
        # A public demonstration must not be able to contact anyone or read a mailbox.
        real_mail = [name for name in PUBLIC_DEMO_FORBIDDEN_ENV if env.get(name)]
        if real_mail or env.get("THENEWHR_EMAIL_PROVIDER", "simulated").lower() not in {"", "auto", "simulated"}:
            errors.append("THENEWHR_PUBLIC_DEMO forbids real email settings: " + ", ".join(real_mail or ["THENEWHR_EMAIL_PROVIDER"]) + ".")
        if int(env.get("THENEWHR_RATE_LIMIT_PER_MINUTE", "0") or 0) <= 0:
            errors.append("THENEWHR_PUBLIC_DEMO needs THENEWHR_RATE_LIMIT_PER_MINUTE above 0.")
        if env.get("NVIDIA_NIM_API_KEY") and int(env.get("THENEWHR_LLM_DAILY_CALLS", "0") or 0) <= 0:
            errors.append("THENEWHR_PUBLIC_DEMO with a hosted model key needs THENEWHR_LLM_DAILY_CALLS above 0.")
    return errors


settings = Settings()
