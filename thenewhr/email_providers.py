"""Real and simulated email providers.

The platform keeps a local simulated outbox by default. When credentials are present,
outbound delivery can use Gmail API, Microsoft Graph or SMTP. Inbound replies can be
polled from IMAP, Gmail or Graph, or received through provider webhooks. Provider
failures are recorded and the next configured provider is tried; simulated delivery
is used only when no real provider is configured.
"""
from __future__ import annotations

import base64
import imaplib
import os
import smtplib
import ssl
from dataclasses import dataclass
from email import policy
from email.message import EmailMessage as PyEmailMessage
from email.parser import BytesParser
from typing import Any, Protocol

import httpx

from .config import settings as app_settings
from .models import EmailMessage


@dataclass
class DeliveryResult:
    status: str
    provider: str
    provider_id: str = ""
    error: str = ""


class EmailProvider(Protocol):
    name: str

    def send(self, message: EmailMessage) -> DeliveryResult:
        ...


class SimulatedProvider:
    name = "simulated"

    def send(self, message: EmailMessage) -> DeliveryResult:
        return DeliveryResult("delivered_simulated", self.name, f"<local-{message.id}@thenewhr.local>")


class SmtpProvider:
    name = "smtp"

    def send(self, message: EmailMessage) -> DeliveryResult:
        if not app_settings.smtp_enabled:
            raise RuntimeError("SMTP is not configured.")
        if not _valid_email(message.to_email):
            return DeliveryResult("failed", self.name, "", "A valid recipient address is required.")
        msg = PyEmailMessage()
        msg["From"] = app_settings.smtp_user
        msg["To"] = message.to_email
        msg["Subject"] = message.subject
        msg["Message-ID"] = f"<{message.id}@thenewhr.local>"
        msg.set_content(message.body)
        try:
            with smtplib.SMTP_SSL(
                app_settings.smtp_host, int(app_settings.smtp_port), timeout=10,
                context=ssl.create_default_context(),
            ) as smtp:
                smtp.login(app_settings.smtp_user, app_settings.smtp_password)
                smtp.send_message(msg)
            return DeliveryResult("delivered", self.name, f"<{message.id}@thenewhr.local>")
        except Exception as exc:
            return DeliveryResult("failed", self.name, "", f"SMTP delivery failed: {exc}"[:300])


class GmailApiProvider:
    name = "gmail"

    def send(self, message: EmailMessage) -> DeliveryResult:
        token = app_settings.gmail_access_token
        if not token:
            raise RuntimeError("Gmail API access token is not configured.")
        raw_message = _mime_message(message)
        encoded = base64.urlsafe_b64encode(raw_message.encode("utf-8")).decode("ascii").rstrip("=")
        url = app_settings.gmail_api_base.rstrip("/") + "/users/me/messages/send"
        try:
            with httpx.Client(timeout=15) as client:
                response = client.post(
                    url, headers={"Authorization": f"Bearer {token}"},
                    json={"raw": encoded},
                )
            if response.status_code >= 400:
                return DeliveryResult("failed", self.name, "", f"Gmail API HTTP {response.status_code}: {response.text[:200]}")
            data = response.json()
            return DeliveryResult("delivered", self.name, str(data.get("id") or ""))
        except Exception as exc:
            return DeliveryResult("failed", self.name, "", f"Gmail API delivery failed: {exc}"[:300])


class MicrosoftGraphProvider:
    name = "graph"

    def send(self, message: EmailMessage) -> DeliveryResult:
        token = app_settings.graph_access_token
        sender = app_settings.graph_sender
        if not token or not sender:
            raise RuntimeError("Microsoft Graph credentials are not configured.")
        url = app_settings.graph_api_base.rstrip("/") + f"/users/{sender}/sendMail"
        payload = {
            "message": {
                "subject": message.subject,
                "body": {"contentType": "Text", "content": message.body},
                "toRecipients": [{"emailAddress": {"address": message.to_email}}],
            },
            "saveToSentItems": True,
        }
        try:
            with httpx.Client(timeout=15) as client:
                response = client.post(
                    url, headers={"Authorization": f"Bearer {token}"}, json=payload)
            if response.status_code >= 400:
                return DeliveryResult("failed", self.name, "", f"Graph HTTP {response.status_code}: {response.text[:200]}")
            return DeliveryResult("delivered", self.name, message.id)
        except Exception as exc:
            return DeliveryResult("failed", self.name, "", f"Graph delivery failed: {exc}"[:300])


def _mime_message(message: EmailMessage) -> str:
    msg = PyEmailMessage()
    msg["From"] = app_settings.smtp_user if app_settings.smtp_enabled else "recruiter@thenewhr.local"
    msg["To"] = message.to_email
    msg["Subject"] = message.subject
    msg["Message-ID"] = f"<{message.id}@thenewhr.local>"
    msg.set_content(message.body)
    return msg.as_string()


def _valid_email(value: str | None) -> bool:
    import re
    return bool(value and re.fullmatch(r"[\w.+-]+@[\w.-]+\.\w{2,}", value))


def outbound_provider_names() -> list[str]:
    raw = os.getenv("THENEWHR_EMAIL_PROVIDER", "auto").lower().strip()
    if raw and raw != "auto":
        return [part.strip() for part in raw.split(",") if part.strip()]
    names: list[str] = []
    if app_settings.gmail_access_token:
        names.append("gmail")
    if app_settings.graph_access_token:
        names.append("graph")
    if app_settings.smtp_enabled:
        names.append("smtp")
    if not names:
        names.append("simulated")
    return names


def build_provider(name: str):
    if name == "simulated":
        return SimulatedProvider()
    if name == "smtp":
        return SmtpProvider()
    if name == "gmail":
        return GmailApiProvider()
    if name == "graph":
        return MicrosoftGraphProvider()
    raise ValueError(f"Unknown email provider: {name}")


def deliver_with_providers(message: EmailMessage) -> DeliveryResult:
    if not _valid_email(message.to_email):  # one check for every provider, before any network call
        return DeliveryResult("failed", "validation", "", "A valid recipient address is required.")
    last: DeliveryResult | None = None
    for name in outbound_provider_names():
        if name == "imap":
            continue
        provider = build_provider(name)
        try:
            result = provider.send(message)
        except Exception as exc:
            result = DeliveryResult("failed", name, "", str(exc)[:300])
        if result.status.startswith("delivered"):
            return result
        last = result
    if last is not None:
        return last
    return SimulatedProvider().send(message)


def imap_fetch_unread(limit: int = 20) -> list[dict[str, str]]:
    host = app_settings.imap_host
    if not host:
        return []
    port = app_settings.imap_port
    mailbox = app_settings.imap_mailbox
    try:
        if app_settings.imap_ssl:
            client = imaplib.IMAP4_SSL(host, port)
        else:
            client = imaplib.IMAP4(host, port)
        client.login(app_settings.imap_user, app_settings.imap_password)
        client.select(mailbox)
        _typ, data = client.search(None, "UNSEEN")
        ids = (data[0].split() if data and data[0] else [])[-limit:]
        messages: list[dict[str, str]] = []
        for message_id in ids:
            _typ, payload = client.fetch(message_id, "(RFC822)")
            if not payload or not payload[0]:
                continue
            raw = payload[0][1]
            parsed = BytesParser(policy=policy.default).parsebytes(raw)
            text = ""
            if parsed.is_multipart():
                for part in parsed.walk():
                    if part.get_content_type() == "text/plain":
                        text = part.get_content()
                        break
            else:
                text = parsed.get_content()
            messages.append({
                "provider": "imap",
                "provider_message_id": str(parsed.get("Message-ID", "")).strip("<>"),
                "from_email": str(parsed.get("From", "")),
                "subject": str(parsed.get("Subject", "")),
                "body": str(text or ""),
                "in_reply_to": str(parsed.get("In-Reply-To", "")).strip("<>"),
                "references": str(parsed.get("References", "")),
            })
            try:
                client.store(message_id, "+FLAGS", "\\Seen")
            except Exception:
                pass
        client.logout()
        return messages
    except Exception:
        return []


def gmail_fetch_unread(limit: int = 20) -> list[dict[str, str]]:
    token = app_settings.gmail_access_token
    if not token:
        return []
    base = app_settings.gmail_api_base.rstrip("/")
    try:
        with httpx.Client(timeout=15) as client:
            listed = client.get(
                base + "/users/me/messages", params={"q": "is:unread in:inbox", "maxResults": limit},
                headers={"Authorization": f"Bearer {token}"},
            )
            if listed.status_code >= 400:
                return []
            ids = [m.get("id") for m in listed.json().get("messages", []) if m.get("id")]
            messages = []
            for message_id in ids:
                detail = client.get(
                    base + f"/users/me/messages/{message_id}", params={"format": "full"},
                    headers={"Authorization": f"Bearer {token}"},
                )
                if detail.status_code >= 400:
                    continue
                data = detail.json()
                headers = {h.get("name", "").lower(): h.get("value", "") for h in data.get("payload", {}).get("headers", [])}
                body = _gmail_body(data.get("payload", {}))
                messages.append({
                    "provider": "gmail",
                    "provider_message_id": str(data.get("id", "")),
                    "from_email": headers.get("from", ""),
                    "subject": headers.get("subject", ""),
                    "body": body,
                    "in_reply_to": headers.get("in-reply-to", "").strip("<>"),
                    "references": headers.get("references", ""),
                })
            return messages
    except Exception:
        return []


def graph_fetch_unread(limit: int = 20) -> list[dict[str, str]]:
    token = app_settings.graph_access_token
    sender = app_settings.graph_sender
    if not token or not sender:
        return []
    base = app_settings.graph_api_base.rstrip("/")
    url = base + f"/users/{sender}/mailFolders/Inbox/messages"
    try:
        with httpx.Client(timeout=15) as client:
            response = client.get(
                url, params={"$filter": "isRead eq false", "$top": limit, "$select": "id,subject,body,from,internetMessageId,conversationId"},
                headers={"Authorization": f"Bearer {token}"},
            )
            if response.status_code >= 400:
                return []
            messages = []
            for item in response.json().get("value", []):
                body = (item.get("body") or {}).get("content", "")
                messages.append({
                    "provider": "graph",
                    "provider_message_id": str(item.get("id", "")),
                    "from_email": ((item.get("from") or {}).get("emailAddress") or {}).get("address", ""),
                    "subject": str(item.get("subject", "")),
                    "body": body,
                    "in_reply_to": "",
                    "references": str(item.get("conversationId", "")),
                })
            return messages
    except Exception:
        return []


def fetch_inbound(provider: str = "auto", limit: int = 20) -> list[dict[str, str]]:
    if provider == "auto":
        if app_settings.gmail_access_token:
            provider = "gmail"
        elif app_settings.graph_access_token:
            provider = "graph"
        elif app_settings.imap_host:
            provider = "imap"
        else:
            provider = "simulated"
    if provider == "gmail":
        return gmail_fetch_unread(limit)
    if provider == "graph":
        return graph_fetch_unread(limit)
    if provider == "imap":
        return imap_fetch_unread(limit)
    return []


def parse_webhook(provider: str, payload: dict[str, Any]) -> list[dict[str, str]]:
    if provider == "gmail":
        # Gmail push notifications only contain a history id; callers should poll.
        return []
    if provider == "graph":
        result = []
        for item in payload.get("value", []):
            resource_data = item.get("resourceData", {}) or {}
            result.append({
                "provider": "graph",
                "provider_message_id": str(resource_data.get("id", "")),
                "from_email": "",
                "subject": "",
                "body": "",
                "event": str(item.get("changeType", "")),
            })
        return result
    if provider == "generic":
        return [payload] if isinstance(payload, dict) else []
    return []


def _gmail_body(payload: dict[str, Any]) -> str:
    body = payload.get("body", {}) or {}
    data = body.get("data")
    if data:
        try:
            return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")
        except Exception:
            pass
    for part in payload.get("parts", []) or []:
        text = _gmail_body(part)
        if text:
            return text
    return ""
