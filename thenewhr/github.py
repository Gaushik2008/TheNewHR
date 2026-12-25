"""Live GitHub public-work lookup with authentication, retries, caching and rate limits.

Only public repository metadata is read: owner, name, primary language and last push
time. Repository code is never downloaded or executed, and popularity is never used
as a competence signal. Private or missing repositories stay unverified and never
reduce a candidate's evidence coverage.

Set ``GITHUB_TOKEN`` to raise the rate limit. Responses are cached for
``GITHUB_CACHE_TTL`` seconds (default 900) in ``.thenewhr_state/github_cache.json``;
a conditional request with an ETag refreshes stale entries cheaply.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .config import BASE_DIR, settings

CACHE_PATH = Path(os.getenv("THENEWHR_GITHUB_CACHE", str(BASE_DIR / ".thenewhr_state" / "github_cache.json")))
CACHE_TTL = int(os.getenv("GITHUB_CACHE_TTL", "900"))
API = "https://api.github.com"


def _headers(etag: str = "") -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "TheNewHR/1.0 (+secure-evidence-review)",
    }
    if settings.github_token:
        headers["Authorization"] = f"Bearer {settings.github_token}"
    if etag:
        headers["If-None-Match"] = etag
    return headers


def _load_cache() -> dict:
    try:
        return json.loads(CACHE_PATH.read_text())
    except Exception:
        return {}


def _save_cache(cache: dict) -> None:
    try:
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, separators=(",", ":")))
        os.chmod(tmp, 0o600)
        tmp.replace(CACHE_PATH)
    except OSError:
        pass


def _fetch_once(url: str, etag: str = "", timeout: float = 10.0) -> tuple[int, dict, str, dict]:
    request = Request(url, headers=_headers(etag))
    try:
        with urlopen(request, timeout=timeout) as response:
            data = json.load(response) if response.status != 304 else None
            return response.status, data, response.headers.get("ETag", ""), dict(response.headers)
    except HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        return exc.code, {"message": body}, exc.headers.get("ETag", "") if exc.headers else "", dict(exc.headers or {})
    except (URLError, TimeoutError, OSError):
        return 0, {"message": "network unavailable"}, "", {}


def _get(path: str, *, timeout: float, use_cache: bool = True) -> dict:
    url = API + path
    cache = _load_cache() if use_cache else {}
    entry = cache.get(path) or {}
    now = time.time()
    if entry and now - float(entry.get("fetched_at", 0)) < CACHE_TTL and "data" in entry:
        return {"status": entry.get("status", 200), "data": entry["data"], "cached": True,
                "etag": entry.get("etag", ""), "rate_limit": entry.get("rate_limit", {})}
    delays = [0.0, 0.7, 1.6]
    last_status, last_data, last_etag, last_headers = 0, {}, "", {}
    for delay in delays:
        if delay:
            time.sleep(delay)
        status, data, etag, headers = _fetch_once(url, entry.get("etag", "") if entry else "", timeout)
        last_status, last_data, last_etag, last_headers = status, data, etag, headers
        if status == 304 and entry:
            entry["fetched_at"] = now
            cache[path] = entry
            _save_cache(cache)
            return {"status": entry.get("status", 200), "data": entry.get("data"), "cached": True,
                    "etag": etag, "rate_limit": headers.get("X-RateLimit-Remaining", "")}
        if status == 200:
            rate = {
                "limit": headers.get("X-RateLimit-Limit", ""),
                "remaining": headers.get("X-RateLimit-Remaining", ""),
                "reset": headers.get("X-RateLimit-Reset", ""),
            }
            cache_path = {**cache, path: {"status": 200, "data": data, "etag": etag,
                                          "fetched_at": now, "rate_limit": rate}}
            _save_cache(cache_path)
            return {"status": 200, "data": data, "cached": False, "etag": etag, "rate_limit": rate}
        if status in {403, 429}:
            retry_after = headers.get("Retry-After", "")
            try:
                wait = float(retry_after) if retry_after else 1.0
            except ValueError:
                wait = 1.0
            time.sleep(min(wait, 3.0))
            continue
        if status in {404, 422}:
            break
    return {"status": last_status, "data": last_data, "cached": False, "etag": last_etag,
            "rate_limit": {"remaining": last_headers.get("X-RateLimit-Remaining", "") if last_headers else ""}}


def fetch_public_work(handle: str, timeout: float | None = None) -> dict:
    """Return owned public repositories with provenance. Never raises for a missing profile."""
    handle = (handle or "").strip()
    timeout = timeout or settings.github_timeout_seconds
    result = {
        "status": "unavailable", "handle": handle, "handle_hash": hashlib.sha256(handle.lower().encode()).hexdigest(),
        "repos": [], "languages": [], "profile_url": f"https://github.com/{handle}",
        "provenance": [], "limitations": (
            "Primary repository language only. Does not prove authorship or proficiency. Private repositories "
            "are not visible. Missing work stays unverified and never penalizes a candidate."
        ),
        "rate_limit": {}, "cached": False, "error": "",
    }
    profile = _get(f"/users/{handle}", timeout=timeout)
    if profile["status"] == 404:
        result.update(status="not_found", limitations="This public GitHub profile does not exist. No penalty applies.")
        return result
    if profile["status"] != 200 or not isinstance(profile.get("data"), dict):
        result.update(status="unavailable", error="GitHub could not be reached or rate-limited the request.",
                      limitations="GitHub was unavailable. Evidence stays unverified; no penalty.")
        return result
    login = str((profile["data"] or {}).get("login") or "")
    if login.lower() != handle.lower():
        result.update(status="invalid", error="Profile login does not match the supplied handle.")
        return result
    repos_response = _get(f"/users/{handle}/repos?sort=pushed&per_page=100", timeout=timeout)
    if repos_response["status"] != 200 or not isinstance(repos_response.get("data"), list):
        result.update(status="unavailable", error="Repository list could not be retrieved.")
        return result
    repos, languages = [], []
    for repo in repos_response["data"][:100]:
        if not isinstance(repo, dict) or repo.get("fork"):
            continue
        owner = ((repo.get("owner") or {}).get("login") or "")
        if owner.lower() != handle.lower():
            continue
        language = repo.get("language") if isinstance(repo.get("language"), str) else ""
        entry = {
            "name": repo.get("name", ""), "url": repo.get("html_url", ""), "owner": owner,
            "language": language, "pushed_at": repo.get("pushed_at", ""),
            "default_branch": repo.get("default_branch", ""), "revision": repo.get("pushed_at", ""),
            "public": not bool(repo.get("private")),
        }
        repos.append(entry)
        if language and language not in languages:
            languages.append(language)
    result["repos"] = repos
    result["languages"] = languages
    result["status"] = "observed" if repos else "no_repositories"
    result["cached"] = bool(profile.get("cached") and repos_response.get("cached"))
    result["rate_limit"] = repos_response.get("rate_limit", {})
    result["provenance"] = [{"source": "https://api.github.com", "path": "users/{handle}/repos",
                             "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                             "authenticated": bool(settings.github_token)}]
    if not repos:
        result["limitations"] = "No owned public repositories found. Evidence stays unverified; no penalty."
    return result
