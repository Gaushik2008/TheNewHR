#!/usr/bin/env python3
"""Smoke-test a deployed instance without modifying recruitment data."""
import argparse
import getpass
import os
from urllib.parse import urlsplit

import httpx


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("base_url")
    parser.add_argument("--coding-disabled", action="store_true")
    args = parser.parse_args()
    if urlsplit(args.base_url).scheme != "https" and urlsplit(args.base_url).hostname not in {"127.0.0.1", "localhost"}:
        raise SystemExit("Use an HTTPS URL for public testing.")
    email = os.getenv("THENEWHR_DEMO_LOGIN_EMAIL", "hr@thenewhr.local")
    password = os.getenv("THENEWHR_DEMO_LOGIN_PASSWORD") or getpass.getpass("Private HR password: ")
    with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=90, follow_redirects=True) as client:
        assert client.get("/api/live").raise_for_status().json()["status"] == "alive"
        assert client.get("/api/ready").raise_for_status().json()["status"] == "ready"
        root = client.get("/").raise_for_status()
        assert "TheNewHR" in root.text and "/assets/" in root.text, "Built frontend missing"
        config = client.get("/api/public-config").raise_for_status().json()
        assert config["local_demo"] is False, "Published local demo login must not be enabled"
        assert client.get("/api/overview").status_code == 401
        assert client.post("/api/auth/login", json={"email": email, "password": "demo1234"}).status_code == 401
        token = client.post("/api/auth/login", json={"email": email, "password": password}).raise_for_status().json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        assert client.get("/api/auth/me", headers=headers).raise_for_status().json()["kind"] == "user"
        client.get("/api/overview", headers=headers).raise_for_status()
        if args.coding_disabled:
            assert config["coding_disabled"] is True
            plan = client.post("/api/campaigns/parse", headers=headers,
                               json={"text": "Hire 2 software developers."}).raise_for_status().json()
            assert plan["valid"], plan["errors"]
            assert plan["plan"]["config"]["technical"]["coding_count"] == 0
            assert "coding" not in plan["plan"]["stages"]
        client.post("/api/auth/logout", headers=headers).raise_for_status()
    print("Smoke checks passed: UI, health, private login, protected endpoint and deployment capability.")


if __name__ == "__main__":
    main()
