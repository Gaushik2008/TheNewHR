"""Contract tests for the email adapters against local fake servers. No real mail is sent."""
from __future__ import annotations

import base64
import json
import threading
from email import message_from_string
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import urlparse

import pytest

from thenewhr import email_providers as ep


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def _reply(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}") if length else {}
        self.server.calls.append({"method": self.command, "path": urlparse(self.path).path, "query": urlparse(self.path).query,
                                  "body": body, "auth": self.headers.get("Authorization", "")})
        status, payload = self.server.routes.get((self.command, urlparse(self.path).path), (404, {"error": "not found"}))
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = _reply


@pytest.fixture()
def fake_api():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.calls, server.routes = [], {}
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server, f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in ("GMAIL_ACCESS_TOKEN", "GRAPH_ACCESS_TOKEN", "SMTP_HOST", "IMAP_HOST", "THENEWHR_EMAIL_PROVIDER"):
        monkeypatch.delenv(name, raising=False)


def _message(to="candidate@example.test"):
    return SimpleNamespace(id="msg_1", to_email=to, subject="Assessment invitation", body="Your test opens on Monday.")


ENV = {"gmail_access_token": "GMAIL_ACCESS_TOKEN", "gmail_api_base": "GMAIL_API_BASE",
       "graph_access_token": "GRAPH_ACCESS_TOKEN", "graph_sender": "GRAPH_SENDER", "graph_api_base": "GRAPH_API_BASE",
       "smtp_enabled": "SMTP_HOST", "imap_host": "IMAP_HOST", "email_webhook_secret": "EMAIL_WEBHOOK_SECRET"}


def _env(monkeypatch, **values):
    for name, value in values.items():
        monkeypatch.setenv(ENV[name], value)


def test_gmail_send_contract_and_error_handling(fake_api, monkeypatch):
    server, url = fake_api
    _env(monkeypatch, gmail_access_token="tok-g", gmail_api_base=url)
    server.routes[("POST", "/users/me/messages/send")] = (200, {"id": "gm-123"})
    result = ep.GmailApiProvider().send(_message())
    assert (result.status, result.provider_id) == ("delivered", "gm-123")
    call = server.calls[-1]
    assert call["auth"] == "Bearer tok-g"
    raw = call["body"]["raw"]
    mime = message_from_string(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode())
    assert mime["To"] == "candidate@example.test" and mime["Subject"] == "Assessment invitation"
    assert "Monday" in mime.get_payload()
    server.routes[("POST", "/users/me/messages/send")] = (401, {"error": "invalid_grant"})
    failed = ep.GmailApiProvider().send(_message())
    assert failed.status == "failed" and "401" in failed.error


def test_graph_send_contract(fake_api, monkeypatch):
    server, url = fake_api
    _env(monkeypatch, graph_access_token="tok-m", graph_sender="hr@example.test", graph_api_base=url)
    server.routes[("POST", "/users/hr@example.test/sendMail")] = (202, {})
    result = ep.MicrosoftGraphProvider().send(_message())
    assert result.status == "delivered"
    body = server.calls[-1]["body"]
    assert body["message"]["toRecipients"] == [{"emailAddress": {"address": "candidate@example.test"}}]
    assert body["message"]["body"] == {"contentType": "Text", "content": "Your test opens on Monday."}
    assert server.calls[-1]["auth"] == "Bearer tok-m"


def test_delivery_falls_back_across_providers_and_rejects_bad_recipients(fake_api, monkeypatch):
    server, url = fake_api
    _env(monkeypatch, gmail_access_token="tok-g", gmail_api_base=url,
         graph_access_token="tok-m", graph_sender="hr@example.test", graph_api_base=url)
    server.routes[("POST", "/users/me/messages/send")] = (503, {"error": "backend"})
    server.routes[("POST", "/users/hr@example.test/sendMail")] = (202, {})
    result = ep.deliver_with_providers(_message())
    assert (result.status, result.provider) == ("delivered", "graph")
    assert [c["path"] for c in server.calls] == ["/users/me/messages/send", "/users/hr@example.test/sendMail"]
    server.calls.clear()
    bad = ep.deliver_with_providers(_message(to="not-an-address"))
    assert bad.status == "failed" and server.calls == []  # nothing left the process
    server.routes[("POST", "/users/hr@example.test/sendMail")] = (500, {})
    assert ep.deliver_with_providers(_message()).status == "failed"  # a real failure is never reported as delivered


def test_smtp_send_and_failure(monkeypatch):
    sent = {}

    class FakeSMTP:
        def __init__(self, host, port, **_kw):
            sent["server"] = (host, port)

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def login(self, user, password):
            sent["login"] = (user, password)

        def send_message(self, msg):
            if sent.get("fail"):
                raise OSError("connection refused")
            sent["msg"] = msg

    monkeypatch.setattr(ep.smtplib, "SMTP_SSL", FakeSMTP)
    _env(monkeypatch, smtp_enabled="smtp.example.test")
    monkeypatch.setenv("SMTP_USER", "hr@example.test")
    monkeypatch.setenv("SMTP_PASSWORD", "pw")
    result = ep.SmtpProvider().send(_message())
    assert result.status == "delivered" and sent["server"][0] == "smtp.example.test"
    assert sent["msg"]["To"] == "candidate@example.test" and sent["msg"]["Message-ID"] == "<msg_1@thenewhr.local>"
    sent["fail"] = True
    failed = ep.SmtpProvider().send(_message())
    assert failed.status == "failed" and "connection refused" in failed.error


def test_imap_fetch_parses_threading_headers(monkeypatch):
    raw = (b"From: Candidate <candidate@example.test>\r\nSubject: Re: Offer\r\nMessage-ID: <reply-9@mail.test>\r\n"
           b"In-Reply-To: <msg_1@thenewhr.local>\r\nReferences: <msg_1@thenewhr.local>\r\n"
           b"Content-Type: text/plain\r\n\r\nI accept the offer.\r\n")
    seen = []

    class FakeIMAP:
        def __init__(self, host, port):
            self.host = host

        def login(self, *_a):
            pass

        def select(self, *_a):
            pass

        def search(self, *_a):
            return "OK", [b"1"]

        def fetch(self, *_a):
            return "OK", [(b"1 (RFC822)", raw)]

        def store(self, message_id, *_a):
            seen.append(message_id)

        def logout(self):
            pass

    monkeypatch.setattr(ep.imaplib, "IMAP4_SSL", FakeIMAP)
    monkeypatch.setattr(ep.imaplib, "IMAP4", FakeIMAP)
    _env(monkeypatch, imap_host="imap.example.test")
    messages = ep.fetch_inbound("imap")
    assert len(messages) == 1 and seen == [b"1"]  # marked seen so it is not processed twice
    m = messages[0]
    assert m["in_reply_to"] == "msg_1@thenewhr.local" and m["provider_message_id"] == "reply-9@mail.test"
    assert "candidate@example.test" in m["from_email"] and m["body"].strip() == "I accept the offer."


def test_gmail_and_graph_inbound_contracts(fake_api, monkeypatch):
    server, url = fake_api
    _env(monkeypatch, gmail_access_token="tok-g", gmail_api_base=url)
    data = base64.urlsafe_b64encode(b"Can we reschedule?").decode().rstrip("=")
    server.routes[("GET", "/users/me/messages")] = (200, {"messages": [{"id": "g1"}]})
    server.routes[("GET", "/users/me/messages/g1")] = (200, {"id": "g1", "payload": {
        "headers": [{"name": "From", "value": "c@example.test"}, {"name": "Subject", "value": "Re: Test"},
                    {"name": "In-Reply-To", "value": "<msg_1@thenewhr.local>"}],
        "parts": [{"body": {"data": data}}]}})
    got = ep.fetch_inbound("gmail")
    assert got == [{"provider": "gmail", "provider_message_id": "g1", "from_email": "c@example.test",
                    "subject": "Re: Test", "body": "Can we reschedule?", "in_reply_to": "msg_1@thenewhr.local",
                    "references": ""}]
    assert "is%3Aunread" in server.calls[0]["query"] or "is:unread" in server.calls[0]["query"]
    _env(monkeypatch, graph_access_token="tok-m", graph_sender="hr@example.test", graph_api_base=url)
    server.routes[("GET", "/users/hr@example.test/mailFolders/Inbox/messages")] = (200, {"value": [{
        "id": "m1", "subject": "Re: Offer", "body": {"content": "I decline."},
        "from": {"emailAddress": {"address": "c@example.test"}}, "conversationId": "conv-1"}]})
    graph = ep.fetch_inbound("graph")
    assert graph[0]["from_email"] == "c@example.test" and graph[0]["body"] == "I decline."
    server.routes[("GET", "/users/me/messages")] = (500, {})
    assert ep.fetch_inbound("gmail") == []  # an outage yields no messages, not an exception


def test_webhook_fails_closed_without_a_secret(client, monkeypatch):
    payload = {"provider_message_id": "x", "status": "delivered"}
    assert client.post("/api/integrations/email/webhook", json=payload).status_code == 403  # no secret configured
    _env(monkeypatch, email_webhook_secret="s3cret-value")
    assert client.post("/api/integrations/email/webhook", json=payload,
                       headers={"X-Email-Webhook-Secret": "wrong"}).status_code == 403
    ok = client.post("/api/integrations/email/webhook", json=payload, headers={"X-Email-Webhook-Secret": "s3cret-value"})
    assert ok.status_code == 200 and ok.json()["accepted"] is True
