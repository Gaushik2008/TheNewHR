"""Configurable LLM provider adapters with fallback, tool calling and cost tracking.

Supported providers:
- ``ollama``: local inference through the Ollama HTTP API (OpenAI-style tools).
- ``nvidia_nim``: NVIDIA NIM chat completions (OpenAI-compatible).
- ``openai``, ``openai_compatible``, ``groq``, ``openrouter``: OpenAI-compatible endpoints.
- ``anthropic``: Anthropic Messages API.
- ``deterministic``: no model; callers must fall back to local deterministic logic.

The chain is configured with ``THENEWHR_LLM_PROVIDER=nvidia_nim,ollama``. A provider
that fails (timeout, HTTP error, empty answer) is skipped and the next one is tried.

``nvidia_nim`` is three models chosen by the task's tier: ``complex`` tasks use the primary model
and fail over to the secondary; ``verify`` tasks (independent second opinions) use the secondary
first, so the check is not made by the model that produced the answer; ``routine`` tasks use the
fast model. A local Ollama model, when configured, is always tried last: it is the offline fallback.
One API key is used; requests are paced under a per-minute ceiling and a 429 is waited out or failed
over, never dodged with another key. Text sent to hosted models has direct identifiers removed.
Every attempt is recorded with tokens, latency and an estimated cost. All reasoning
output is advisory: deterministic checks still validate answers, evidence and policy.
"""
from __future__ import annotations

import json
import os
import re
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from typing import Any

import httpx
from sqlalchemy.orm import Session

from . import observability, usage
from .config import settings
from .models import LLMInvocation
from .utils import dumps, new_id, now_iso

PROVIDER_NAMES = {
    "deterministic", "ollama", "nvidia_nim", "openai", "openai_compatible",
    "groq", "openrouter", "anthropic", "auto",
}


# Which model tier a call needs. Anything not listed is treated as complex.
TIER_BY_PURPOSE = {
    "supervisor_plan": "plan", "rubric_evaluation": "complex", "reply_classification": "complex",
    "question_topics": "complex", "technical_topics": "complex",
    "reply_second_opinion": "verify", "rubric_verification": "verify", "plan_verification": "verify",
    "gd_topics": "routine", "communication_draft": "routine", "provider_test": "routine",
}
# "plan": the primary only. The secondary timed out on long planning requests when measured, so a plan that
# the primary cannot give is built by rules instead of waiting for another model.
NIM_ROLES_BY_TIER = {"complex": ("primary", "secondary"), "verify": ("secondary", "primary"),
                     "routine": ("fast", "secondary"), "plan": ("primary",)}
REASONING_MIN_TOKENS = 4096  # room for a reasoning model to think and still answer
THINK_RE = re.compile(r"<think>.*?</think>\s*", re.S)


class LLMUnavailable(RuntimeError):
    """No configured provider could answer the request."""


@dataclass
class ProviderSpec:
    name: str
    kind: str  # ollama | openai | anthropic
    base_url: str
    model: str
    api_key: str = ""
    cost_input: float = 0.0
    cost_output: float = 0.0
    role: str = ""  # primary | secondary | fast for nvidia_nim
    extra: dict = field(default_factory=dict)  # extra request fields, e.g. reasoning settings


@dataclass
class LLMResponse:
    text: str
    provider: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    attempts: int = 1
    fallback_used: bool = False
    tool_calls: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    served_model: str = ""  # the model name the provider reports in its answer

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def as_dict(self) -> dict:
        return {
            "provider": self.provider, "model": self.model, "text": self.text,
            "prompt_tokens": self.prompt_tokens, "completion_tokens": self.completion_tokens,
            "cost_usd": self.cost_usd, "latency_ms": self.latency_ms,
            "attempts": self.attempts, "fallback_used": self.fallback_used,
            "tool_calls": self.tool_calls, "errors": self.errors,
        }


def _float_env(name: str, default: str = "0") -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return 0.0


def provider_specs(chain: list[str] | None = None, tier: str = "complex") -> list[ProviderSpec]:
    """Resolve the configured provider chain into concrete endpoints, in the order they are tried for this tier."""
    names = chain or settings.llm_chain
    specs: list[ProviderSpec] = []
    expanded: list[str] = []
    for name in names:
        if name == "auto":
            if settings.ollama_base_url and _ollama_reachable():
                expanded.append("ollama")
            if settings.nim_api_key:
                expanded.append("nvidia_nim")
            if os.getenv("OPENAI_API_KEY"):
                expanded.append("openai")
            if not expanded:
                expanded.append("deterministic")
        else:
            expanded.append(name)
    for name in expanded:
        if name == "deterministic":
            continue
        if name == "ollama":
            specs.append(ProviderSpec(
                "ollama", "ollama", settings.ollama_base_url, settings.ollama_model,
                cost_input=_float_env("THENEWHR_OLLAMA_COST_INPUT_PER_MILLION"),
                cost_output=_float_env("THENEWHR_OLLAMA_COST_OUTPUT_PER_MILLION"),
            ))
        elif name == "nvidia_nim":
            if not settings.nim_api_key:
                continue
            models = {"primary": settings.nim_model, "secondary": settings.nim_model_secondary,
                      "fast": settings.nim_model_fast}
            for role in NIM_ROLES_BY_TIER.get(tier, NIM_ROLES_BY_TIER["complex"]):
                if any(s.name == "nvidia_nim" and s.model == models[role] for s in specs):
                    continue  # the same model configured for two roles is tried once
                specs.append(ProviderSpec(
                    "nvidia_nim", "openai", settings.nim_base_url, models[role], settings.nim_api_key,
                    _float_env("THENEWHR_NIM_COST_INPUT_PER_MILLION"),
                    _float_env("THENEWHR_NIM_COST_OUTPUT_PER_MILLION"),
                    role=role, extra=settings.nim_extra_body(role),
                ))
        elif name in {"openai", "openai_compatible", "groq", "openrouter"}:
            defaults = {
                "openai": ("https://api.openai.com/v1", "gpt-4o-mini", "OPENAI_API_KEY", "OPENAI_MODEL"),
                "groq": ("https://api.groq.com/openai/v1", "llama-3.1-8b-instant", "GROQ_API_KEY", "GROQ_MODEL"),
                "openrouter": ("https://openrouter.ai/api/v1", "openai/gpt-4o-mini", "OPENROUTER_API_KEY", "OPENROUTER_MODEL"),
                "openai_compatible": ("", "", "OPENAI_COMPATIBLE_API_KEY", "OPENAI_COMPATIBLE_MODEL"),
            }[name]
            base = os.getenv("OPENAI_COMPATIBLE_BASE_URL" if name == "openai_compatible" else f"{name.upper()}_BASE_URL", defaults[0])
            model = os.getenv(defaults[3], defaults[1])
            key = os.getenv(defaults[2], "") or (settings.nim_api_key if name == "openai_compatible" else "")
            if not base or not key or not model:
                continue
            specs.append(ProviderSpec(name, "openai", base.rstrip("/"), model, key,
                                      _float_env(f"THENEWHR_{name.upper()}_COST_INPUT_PER_MILLION"),
                                      _float_env(f"THENEWHR_{name.upper()}_COST_OUTPUT_PER_MILLION")))
        elif name == "anthropic":
            key = os.getenv("ANTHROPIC_API_KEY", "")
            if not key:
                continue
            specs.append(ProviderSpec("anthropic", "anthropic", "https://api.anthropic.com",
                                      os.getenv("ANTHROPIC_MODEL", "claude-3-5-haiku-latest"), key,
                                      _float_env("THENEWHR_ANTHROPIC_COST_INPUT_PER_MILLION"),
                                      _float_env("THENEWHR_ANTHROPIC_COST_OUTPUT_PER_MILLION")))
    # The local model is the offline fallback: it never runs ahead of a hosted model that is configured.
    hosted = [s for s in specs if s.kind != "ollama"]
    if tier == "plan" and hosted:
        return hosted
    return sorted(specs, key=lambda s: s.kind == "ollama") if hosted else specs


_NIM_CALLS: list[float] = []   # start times of recent NVIDIA requests, for pacing
_NIM_COOLDOWN = {"until": 0.0}  # set when NVIDIA answers 429


def _nim_pace(max_wait: float = 20.0) -> None:
    """Keep one key under its per-minute ceiling and honour a 429 cooldown. Raise instead of waiting long.

    The deployment-wide daily call budget is enforced durably in :func:`thenewhr.usage.prepare_hosted_call`
    (shared across workers and restarts), not in process memory.
    """
    now = time.monotonic()
    _NIM_CALLS[:] = [t for t in _NIM_CALLS if now - t < 60]
    wait = max(0.0, _NIM_COOLDOWN["until"] - now)
    if len(_NIM_CALLS) >= settings.nim_requests_per_minute:
        wait = max(wait, 60 - (now - _NIM_CALLS[0]))
    if wait > max_wait:
        raise LLMUnavailable(f"nvidia_nim rate limit: next request allowed in {wait:.0f}s")
    if wait > 0:
        time.sleep(wait)
    _NIM_CALLS.append(time.monotonic())


_REDACT_NAMES: ContextVar[tuple[str, ...]] = ContextVar("thenewhr_redact_names", default=())


@contextmanager
def redacting_names(*names: str):
    """Model calls made inside this block have these people's names removed before text leaves the machine."""
    token = _REDACT_NAMES.set(tuple(n for n in names if n))
    try:
        yield
    finally:
        _REDACT_NAMES.reset(token)


def _redact_messages(messages: list[dict]):
    """Copy of the messages with personal data minimised, for providers outside this machine, and the
    stand-ins used for names so that the answer can be mapped back locally."""
    from .privacy import EMAIL_RE, URL_RE, Pseudonyms, redact_for_hosted_model
    names = _REDACT_NAMES.get()
    pseudonyms = Pseudonyms()
    text = " ".join(m["content"] for m in messages if isinstance(m.get("content"), str))
    text = URL_RE.sub(" ", EMAIL_RE.sub(" ", text))  # an address is not evidence that a word is ordinary vocabulary
    known_words = frozenset(re.findall(r"\b[a-z][a-z'-]+\b", text))
    return [{**m, "content": redact_for_hosted_model(m["content"], names, pseudonyms, known_words)}
            if isinstance(m.get("content"), str) else m for m in messages], pseudonyms


def _ollama_reachable() -> bool:
    try:
        response = httpx.get(settings.ollama_base_url + "/api/tags", timeout=1.5)
        return response.status_code == 200
    except Exception:
        return False


def resolve_endpoint(base: str, path: str) -> str:
    base = base.rstrip("/")
    if base.endswith("/v1") or base.endswith("/openai"):
        return base + path
    return base + "/v1" + path


def _tool_calls_openai(message: dict) -> list[dict]:
    calls = []
    for call in message.get("tool_calls") or []:
        fn = call.get("function") or {}
        args = fn.get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                args = {"raw": args}
        calls.append({"id": call.get("id", ""), "name": fn.get("name", ""), "arguments": args or {}})
    return calls


def _call_openai(spec: ProviderSpec, messages: list[dict], *, tools: list[dict] | None,
                 temperature: float, max_tokens: int, timeout: float) -> LLMResponse:
    if spec.role in {"primary", "secondary"} and (spec.extra.get("chat_template_kwargs") or {}).get("enable_thinking", True):
        max_tokens = max(max_tokens, REASONING_MIN_TOKENS)
    body: dict[str, Any] = {
        "model": spec.model, "messages": messages, "temperature": temperature,
        "max_tokens": max_tokens, **spec.extra,
    }
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    if spec.name == "nvidia_nim":
        _nim_pace()
    start = time.perf_counter()
    with httpx.Client(timeout=timeout) as client:
        response = client.post(
            resolve_endpoint(spec.base_url, "/chat/completions"),
            headers={"Authorization": f"Bearer {spec.api_key}", "Content-Type": "application/json"},
            json=body,
        )
    latency = round((time.perf_counter() - start) * 1000, 1)
    if response.status_code == 429 and spec.name == "nvidia_nim":
        try:
            retry_after = float(response.headers.get("retry-after", "30"))
        except ValueError:
            retry_after = 30.0
        _NIM_COOLDOWN["until"] = time.monotonic() + min(max(retry_after, 1.0), 120.0)
    if response.status_code >= 400:
        raise LLMUnavailable(f"{spec.name} returned HTTP {response.status_code}: {response.text[:200]}")
    data = response.json()
    choice = (data.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    text = message.get("content") or ""
    if isinstance(text, list):  # some providers return content parts
        text = "".join(part.get("text", "") for part in text if isinstance(part, dict))
    text = THINK_RE.sub("", text)  # reasoning is not part of the answer
    usage = data.get("usage") or {}
    prompt_tokens = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
    if not text.strip() and not message.get("tool_calls"):
        raise LLMUnavailable(f"{spec.name} returned an empty answer.")
    return LLMResponse(
        text=text, provider=spec.name, model=spec.model, prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens, latency_ms=latency,
        cost_usd=round(prompt_tokens / 1_000_000 * spec.cost_input + completion_tokens / 1_000_000 * spec.cost_output, 8),
        tool_calls=_tool_calls_openai(message), served_model=str(data.get("model") or ""),
    )


def _call_ollama(spec: ProviderSpec, messages: list[dict], *, tools: list[dict] | None,
                 temperature: float, max_tokens: int, timeout: float) -> LLMResponse:
    body: dict[str, Any] = {
        "model": spec.model, "messages": messages, "stream": False,
        # Qwen3-style models keep reasoning tokens separate; the structured answer must not be cut off.
        "think": os.getenv("THENEWHR_OLLAMA_THINK", "0").lower() in {"1", "true", "yes"},
        "options": {"temperature": temperature, "num_predict": max_tokens},
    }
    if tools:
        body["tools"] = tools
    start = time.perf_counter()
    with httpx.Client(timeout=timeout) as client:
        response = client.post(spec.base_url + "/api/chat", json=body)
    latency = round((time.perf_counter() - start) * 1000, 1)
    if response.status_code >= 400:
        raise LLMUnavailable(f"ollama returned HTTP {response.status_code}: {response.text[:200]}")
    data = response.json()
    message = data.get("message") or {}
    text = message.get("content") or ""
    calls = []
    for call in message.get("tool_calls") or []:
        fn = call.get("function") or {}
        args = fn.get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                args = {"raw": args}
        calls.append({"id": call.get("id", ""), "name": fn.get("name", ""), "arguments": args or {}})
    if not text.strip() and not calls:
        raise LLMUnavailable("ollama returned an empty answer.")
    prompt_tokens = int(data.get("prompt_eval_count") or 0)
    completion_tokens = int(data.get("eval_count") or 0)
    return LLMResponse(
        text=text, provider=spec.name, model=spec.model, prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens, latency_ms=latency,
        cost_usd=round(prompt_tokens / 1_000_000 * spec.cost_input + completion_tokens / 1_000_000 * spec.cost_output, 8),
        tool_calls=calls,
    )


def _call_anthropic(spec: ProviderSpec, messages: list[dict], *, tools: list[dict] | None,
                    temperature: float, max_tokens: int, timeout: float) -> LLMResponse:
    system = "\n".join(m["content"] for m in messages if m.get("role") == "system")
    converted = [m for m in messages if m.get("role") != "system"]
    body: dict[str, Any] = {
        "model": spec.model, "messages": converted, "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if system:
        body["system"] = system
    if tools:
        body["tools"] = [
            {"name": t["function"]["name"], "description": t["function"].get("description", ""),
             "input_schema": t["function"].get("parameters") or {"type": "object", "properties": {}}}
            for t in tools
        ]
    start = time.perf_counter()
    with httpx.Client(timeout=timeout) as client:
        response = client.post(
            spec.base_url.rstrip("/") + "/v1/messages",
            headers={"x-api-key": spec.api_key, "anthropic-version": "2023-06-01",
                     "Content-Type": "application/json"},
            json=body,
        )
    latency = round((time.perf_counter() - start) * 1000, 1)
    if response.status_code >= 400:
        raise LLMUnavailable(f"anthropic returned HTTP {response.status_code}: {response.text[:200]}")
    data = response.json()
    text_parts = [block.get("text", "") for block in data.get("content") or [] if block.get("type") == "text"]
    calls = [{"id": block.get("id", ""), "name": block.get("name", ""), "arguments": block.get("input") or {}}
             for block in data.get("content") or [] if block.get("type") == "tool_use"]
    text = "".join(text_parts)
    if not text.strip() and not calls:
        raise LLMUnavailable("anthropic returned an empty answer.")
    usage = data.get("usage") or {}
    prompt_tokens = int(usage.get("input_tokens") or 0)
    completion_tokens = int(usage.get("output_tokens") or 0)
    return LLMResponse(
        text=text, provider=spec.name, model=spec.model, prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens, latency_ms=latency,
        cost_usd=round(prompt_tokens / 1_000_000 * spec.cost_input + completion_tokens / 1_000_000 * spec.cost_output, 8),
        tool_calls=calls,
    )


_ADAPTERS = {"openai": _call_openai, "ollama": _call_ollama, "anthropic": _call_anthropic}


def chat(
    messages: list[dict],
    *,
    tools: list[dict] | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    timeout: float | None = None,
    chain: list[str] | None = None,
    db: Session | None = None,
    org_id: str = "",
    campaign_id: str = "",
    task_id: str = "",
    purpose: str = "reasoning",
    tier: str | None = None,
    thinking: bool | None = None,
) -> LLMResponse:
    """Call the first healthy provider in the chain. Raise LLMUnavailable when all fail.

    ``thinking`` overrides the reasoning switch for this call on models that have one (a bounded task
    does not need thousands of reasoning tokens).
    """
    specs = provider_specs(chain, tier or TIER_BY_PURPOSE.get(purpose, "complex"))
    if thinking is not None:
        specs = [replace(s, extra={**s.extra, "chat_template_kwargs": {"enable_thinking": thinking}})
                 if "chat_template_kwargs" in s.extra else s for s in specs]
    hosted_messages, pseudonyms = _redact_messages(messages)
    from .privacy import contains_sensitive, residual_identifiers
    leftover = [found for m in hosted_messages if isinstance(m.get("content"), str) for found in residual_identifiers(m["content"])]
    if leftover or any(m.get("role") != "system" and isinstance(m.get("content"), str) and contains_sensitive(m["content"]) for m in messages):
        # Health, belief and similar disclosures cannot be redacted reliably, and a request that still holds an
        # address, number or identifier after redaction means redaction did not work: such text stays on this machine.
        specs = [s for s in specs if s.kind == "ollama"]
        if not specs:
            raise LLMUnavailable("Sensitive personal information is not sent to a hosted model; a person reads this.")
    if not specs:
        raise LLMUnavailable("No LLM provider is configured.")
    temperature = settings.llm_temperature if temperature is None else temperature
    max_tokens = settings.llm_max_tokens if max_tokens is None else max_tokens
    timeout = settings.llm_timeout_seconds if timeout is None else timeout

    # Durable usage protection for hosted inference: emergency kill switch, global
    # and per-tenant daily call/token budgets and a concurrency ceiling. When a
    # ceiling is reached we keep a local provider if the chain has one; otherwise
    # raise LLMUnavailable so the caller's deterministic rules take over.
    lease_owner: str | None = None
    if any(spec.kind != "ollama" for spec in specs):
        decision = usage.prepare_hosted_call(org_id)
        if not decision["proceed"]:
            local_specs = [spec for spec in specs if spec.kind == "ollama"]
            if local_specs:
                specs = local_specs
            else:
                raise LLMUnavailable(decision["reason"])
        else:
            lease_owner = decision["lease"]

    errors: list[str] = []
    attempt_no = 0
    for position, spec in enumerate(specs):
        # Bounded retries per provider (THENEWHR_LLM_RETRIES), then the next provider in the chain.
        for retry in range(settings.llm_retries + 1):
            attempt_no += 1
            started = time.perf_counter()
            try:
                result = _ADAPTERS[spec.kind](
                    spec, messages if spec.kind == "ollama" else hosted_messages, tools=tools, temperature=temperature,
                    max_tokens=max_tokens, timeout=timeout,
                )
                if spec.kind != "ollama":
                    result.text = pseudonyms.restore(result.text)
                result.attempts = attempt_no
                result.fallback_used = position > 0
                result.errors = list(errors)
                _record(db, org_id, campaign_id, task_id, purpose, result, errors)
                usage.record_model_tokens(org_id, result.total_tokens, _db=db)
                usage.release_slot(lease_owner)
                return result
            except Exception as exc:  # transport error, timeout or bad payload
                last_error = str(exc)[:300] or type(exc).__name__
                errors.append(f"{spec.name}: {last_error}")
                _record_error(db, org_id, campaign_id, task_id, purpose, spec, last_error,
                              round((time.perf_counter() - started) * 1000, 1), attempt_no)
                if retry < settings.llm_retries:
                    time.sleep(min(2.0, 0.5 * (retry + 1)))
    usage.release_slot(lease_owner)
    raise LLMUnavailable("All configured LLM providers failed. " + " | ".join(errors[-3:]))


def _record(db: Session | None, org_id: str, campaign_id: str, task_id: str, purpose: str,
            result: LLMResponse, errors: list[str]) -> None:
    observability.emit("llm", purpose, {
        "purpose": purpose, "provider": result.provider, "model": result.model, "latency_ms": result.latency_ms,
        "prompt_tokens": result.prompt_tokens, "completion_tokens": result.completion_tokens, "cost_usd": result.cost_usd,
        "attempts": result.attempts, "fallback_used": result.fallback_used, "status": "ok", "campaign_id": campaign_id})
    if db is None:
        return
    try:
        db.add(LLMInvocation(
            id=new_id("llm_"), org_id=org_id or "", campaign_id=campaign_id or "", task_id=task_id or "",
            purpose=purpose, provider=result.provider, model=result.model,
            status="fallback" if result.fallback_used else "ok", attempts=result.attempts,
            fallback_used=result.fallback_used, prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens, cost_usd=result.cost_usd,
            latency_ms=result.latency_ms, detail=dumps({"errors": errors[-5:]}), created_at=now_iso(),
        ))
        db.flush()
    except Exception:
        pass


def _record_error(db: Session | None, org_id: str, campaign_id: str, task_id: str, purpose: str,
                  spec: ProviderSpec, error: str, latency_ms: float, attempts: int) -> None:
    observability.emit("llm", purpose, {"purpose": purpose, "provider": spec.name, "model": spec.model, "latency_ms": latency_ms,
                                        "status": "error", "error_type": "provider_error", "campaign_id": campaign_id})
    if db is None:
        return
    try:
        db.add(LLMInvocation(
            id=new_id("llm_"), org_id=org_id or "", campaign_id=campaign_id or "", task_id=task_id or "",
            purpose=purpose, provider=spec.name, model=spec.model, status="error",
            attempts=attempts, error=error, latency_ms=latency_ms, created_at=now_iso(),
        ))
        db.flush()
    except Exception:
        pass


def extract_json(text: str) -> dict | list | None:
    """Read the first JSON object or array from model output, tolerating fences."""
    if not text:
        return None
    cleaned = re.sub(r"```(?:json)?", "", text).replace("```", "").strip()
    for candidate in (cleaned,):
        try:
            return json.loads(candidate)
        except Exception:
            pass
    start = min([i for i in (cleaned.find("{"), cleaned.find("[")) if i >= 0], default=-1)
    if start < 0:
        return None
    for end in range(len(cleaned), start, -1):
        try:
            return json.loads(cleaned[start:end])
        except Exception:
            continue
    return None


def chat_json(
    messages: list[dict],
    *,
    required: list[str] | None = None,
    repair_attempts: int = 1,
    schema_hint: dict | None = None,
    **kwargs: Any,
) -> tuple[dict, LLMResponse]:
    """Ask for JSON, validate required keys, and repair once when the answer is malformed."""
    request = list(messages)
    if schema_hint is not None:
        request.append({"role": "user", "content": "Return one JSON value that matches this shape:\n" + json.dumps(schema_hint)})
    last_text = ""
    for attempt in range(repair_attempts + 1):
        response = chat(request, **kwargs)
        parsed = extract_json(response.text)
        last_text = response.text
        if isinstance(parsed, dict) and all(key in parsed for key in (required or [])):
            return parsed, response
        if isinstance(parsed, list) and not required:
            return {"items": parsed}, response
        request = list(request) + [
            {"role": "assistant", "content": response.text[:2000]},
            {"role": "user", "content": "That answer was not valid JSON with the required keys. Return only the JSON value, no prose."},
        ]
    raise LLMUnavailable("The provider did not return valid JSON: " + last_text[:200])


def _ollama_models(path: str) -> set[str] | None:
    """Model names the Ollama server lists at /api/tags (installed) or /api/ps (loaded). None: not reachable."""
    try:
        response = httpx.get(settings.ollama_base_url + path, timeout=1.5)
        response.raise_for_status()
        return {m.get("name", "") for m in response.json().get("models", [])}
    except Exception:
        return None


_NIM_LISTING: dict = {"at": 0.0, "models": None}


def _nim_listed_models() -> set[str] | None:
    """Model ids the NVIDIA API lists, cached for a minute. The listing needs no key and uses no quota."""
    if time.monotonic() - _NIM_LISTING["at"] > 60 or _NIM_LISTING["models"] is None:
        try:
            response = httpx.get(resolve_endpoint(settings.nim_base_url, "/models"), timeout=5)
            response.raise_for_status()
            _NIM_LISTING["models"] = {m.get("id", "") for m in response.json().get("data", [])}
        except Exception:
            _NIM_LISTING["models"] = None
        _NIM_LISTING["at"] = time.monotonic()
    return _NIM_LISTING["models"]


def provider_availability(spec: ProviderSpec) -> dict:
    """Cheap check, no generation: is this provider likely to answer? Hosted providers are only checked for a key."""
    if spec.name == "nvidia_nim":
        listed = _nim_listed_models()
        if listed is None:
            return {"available": False, "reason": "NVIDIA API not reachable"}
        return {"available": spec.model in listed, "role": spec.role,
                "reason": "listed by the NVIDIA API" if spec.model in listed else f"model {spec.model} is not listed by the NVIDIA API"}
    if spec.kind != "ollama":
        return {"available": bool(spec.api_key), "reason": "key present, not probed" if spec.api_key else "no API key"}
    installed = _ollama_models("/api/tags")
    if installed is None:
        return {"available": False, "reason": "Ollama server not reachable"}
    names = {spec.model, spec.model + ":latest"}
    if not installed & names:
        return {"available": False, "reason": f"model {spec.model} is not installed"}
    loaded = _ollama_models("/api/ps") or set()
    others = sorted(loaded - names)
    return {"available": True, "loaded": bool(loaded & names),
            "reason": "loaded" if loaded & names else "installed, loads on first call",
            "other_loaded_models": others}  # another application's model may be using the memory


def provider_status() -> dict:
    """Health summary for the UI and deployment checks. No secrets are returned."""
    specs = provider_specs()
    resolved = [{"name": s.name, "kind": s.kind, "model": s.model,
                 "base_url": s.base_url, "cost_input_per_million": s.cost_input,
                 "cost_output_per_million": s.cost_output, **provider_availability(s)} for s in specs]
    active = next((r for r in resolved if r["available"]), None)
    status = {
        "configured_chain": settings.llm_chain,
        "resolved": resolved,
        "ollama_reachable": _ollama_reachable(),
        "nvidia_nim_key_present": bool(settings.nim_api_key),
        "deterministic_fallback": True,
        # The order in which models are tried for each kind of task.
        "tiers": {tier: [f"{s.name}:{s.model}" for s in provider_specs(tier=tier)] for tier in NIM_ROLES_BY_TIER},
        "nvidia_nim_requests_per_minute": settings.nim_requests_per_minute,
        "timeout_seconds": settings.llm_timeout_seconds,
        "retries_per_provider": settings.llm_retries,
        # "model" means a real provider is expected to answer; "rules" means no model is in use.
        "execution": "model" if active else "rules",
        "active_model": f"{active['name']}:{active['model']}" if active else "",
        "fallback_reason": "" if active else (
            "; ".join(f"{r['name']}: {r['reason']}" for r in resolved) or "no model provider configured"),
    }
    return status


def usage_summary(db: Session, org_id: str, campaign_id: str = "") -> dict:
    from sqlalchemy import func, select

    query = select(
        func.count(LLMInvocation.id), func.sum(LLMInvocation.prompt_tokens),
        func.sum(LLMInvocation.completion_tokens), func.sum(LLMInvocation.cost_usd),
        func.sum(LLMInvocation.latency_ms),
    ).where(LLMInvocation.org_id == org_id)
    if campaign_id:
        query = query.where(LLMInvocation.campaign_id == campaign_id)
    total, prompt_tokens, completion_tokens, cost, latency = db.execute(query).one()
    by_provider = {}
    rows = db.execute(
        select(LLMInvocation.provider, func.count(LLMInvocation.id), func.sum(LLMInvocation.prompt_tokens),
               func.sum(LLMInvocation.completion_tokens), func.sum(LLMInvocation.cost_usd))
        .where(LLMInvocation.org_id == org_id, *( [LLMInvocation.campaign_id == campaign_id] if campaign_id else []))
        .group_by(LLMInvocation.provider)
    ).all()
    for provider, count, pt, ct, p_cost in rows:
        by_provider[provider or "unknown"] = {
            "calls": int(count or 0), "prompt_tokens": int(pt or 0), "completion_tokens": int(ct or 0),
            "cost_usd": round(float(p_cost or 0.0), 8),
        }
    errors = db.scalar(
        select(func.count(LLMInvocation.id)).where(
            LLMInvocation.org_id == org_id, LLMInvocation.status == "error",
            *([LLMInvocation.campaign_id == campaign_id] if campaign_id else []),
        )
    )
    fallbacks = db.scalar(
        select(func.count(LLMInvocation.id)).where(
            LLMInvocation.org_id == org_id, LLMInvocation.fallback_used.is_(True),
            *([LLMInvocation.campaign_id == campaign_id] if campaign_id else []),
        )
    )
    return {
        "calls": int(total or 0), "prompt_tokens": int(prompt_tokens or 0),
        "completion_tokens": int(completion_tokens or 0),
        "total_tokens": int((prompt_tokens or 0) + (completion_tokens or 0)),
        "cost_usd": round(float(cost or 0.0), 8),
        "average_latency_ms": round(float(latency or 0.0) / total, 1) if total else 0.0,
        "failed_attempts": int(errors or 0), "fallbacks": int(fallbacks or 0),
        "by_provider": by_provider,
    }
