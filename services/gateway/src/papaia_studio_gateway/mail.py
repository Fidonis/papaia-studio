"""Outbound mail as a checked sink (S12, ADR-0043).

Mail targets are administrator configuration: fixed recipients, a class
ceiling, an audience and an hourly limit. An app only names the target and
supplies subject, plain text and optionally attachments (exports or photos
it produced in this session). On top of the egress checks every sink has
(policy scope, target allowlist, target ceiling, reader clauses):

* ``special`` and ``professional_secret`` data never goes to mail;
* if any recipient's domain is not one of the tenant's
  ``internal_mail_domains``, the label may be at most the preset's
  ``mail_external_max_class`` (at most ``partner_contact``);
* attachment labels join the frame label before these checks;
* at most ``max_per_hour`` mails per target and hour
  (``gateway.egress_counters``, shared by all replicas).

Messages are plain text only (no HTML, so no tracking pixels or scripts) with
fixed headers: ``From`` is ``PAPAIA_STUDIO_SMTP_FROM``, ``Auto-Submitted:
auto-generated`` stops auto-replies, ``X-Papaia-Studio-App`` names the app,
and a footer names app and version so recipients know where it came from.

Transport security: STARTTLS on the submission port (default 587) is
required; ``PAPAIA_STUDIO_SMTP_TLS=implicit`` uses TLS from the first byte
(port 465). An unencrypted connection is not offered.
"""

from __future__ import annotations

import asyncio
import smtplib
import ssl
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from typing import Any, Literal, Protocol

from psycopg_pool import AsyncConnectionPool

from papaia_studio_core.classes import DataClass

__all__ = [
    "MAIL_FORBIDDEN_CLASSES",
    "MAX_ATTACHMENTS_BYTES",
    "EgressCounters",
    "MailAttachment",
    "MailDeliveryError",
    "MailSettings",
    "Mailer",
    "MemoryEgressCounters",
    "PostgresEgressCounters",
    "external_recipients",
]

MAX_ATTACHMENTS_BYTES = 5 * 1024 * 1024
MAIL_FORBIDDEN_CLASSES = frozenset({DataClass.SPECIAL, DataClass.PROFESSIONAL_SECRET})


class MailDeliveryError(RuntimeError):
    """The relay could not be reached or refused the message."""


@dataclass(frozen=True, slots=True)
class MailSettings:
    """SMTP relay settings (``PAPAIA_STUDIO_SMTP_*``)."""

    enabled: bool = False
    host: str | None = None
    port: int = 587
    tls: Literal["starttls", "implicit"] = "starttls"
    username: str | None = None
    password: str | None = None
    sender: str | None = None
    timeout: float = 15.0
    #: CA bundle for the relay certificate (tests point it at their own CA).
    ca_file: str | None = None


@dataclass(frozen=True, slots=True)
class MailAttachment:
    """A file attached to a mail."""

    filename: str
    media_type: str
    content: bytes


def external_recipients(recipients: Sequence[str], internal_domains: Sequence[str]) -> list[str]:
    """Recipients whose domain is not one of the organisation's own."""
    internal = {d.lower().rstrip(".") for d in internal_domains}
    return [r for r in recipients if r.rsplit("@", 1)[-1].lower().rstrip(".") not in internal]


class Mailer:
    """Builds and submits plain-text messages."""

    def __init__(self, settings: MailSettings) -> None:
        self._settings = settings

    @property
    def enabled(self) -> bool:
        """Whether app mail (``egress.send``) is switched on and configured."""
        return self._settings.enabled and self.configured

    @property
    def configured(self) -> bool:
        """Whether a relay and a sender are set (notice mail needs only this)."""
        s = self._settings
        return bool(s.host) and bool(s.sender)

    def build_notice(
        self,
        *,
        recipient: str,
        subject: str,
        text: str,
        kind: str,
        sender_name: str | None = None,
    ) -> EmailMessage:
        """A platform notice (ADR-0056): plain text, one recipient, no app involved.

        The control plane composed subject and text; the gateway only adds the
        fixed headers, so a notice cannot carry HTML or further recipients.
        ``sender_name`` is the installation's name (PLT-78 with Ä-32: one
        sender name for every module).
        """
        if self._settings.sender is None:
            raise MailDeliveryError("no sender configured")
        message = EmailMessage()
        message["From"] = (
            formataddr((" ".join(sender_name.split())[:80], self._settings.sender))
            if sender_name
            else self._settings.sender
        )
        message["To"] = recipient
        message["Subject"] = " ".join(subject.split())[:200]
        message["Date"] = formatdate(localtime=False)
        message["Message-ID"] = make_msgid(domain=self._settings.sender.rsplit("@", 1)[-1])
        message["Auto-Submitted"] = "auto-generated"
        message["X-Papaia-Studio-Notice"] = kind
        message.set_content(text, subtype="plain", charset="utf-8")
        return message

    def build(  # noqa: PLR0913 - one argument per header or part
        self,
        *,
        recipients: Sequence[str],
        subject: str,
        text: str,
        app_slug: str,
        app_name: str,
        version: str,
        attachments: Sequence[MailAttachment] = (),
    ) -> EmailMessage:
        """The message: plain text, fixed headers and the origin footer."""
        if self._settings.sender is None:
            raise MailDeliveryError("no sender configured")
        message = EmailMessage()
        message["From"] = self._settings.sender
        message["To"] = ", ".join(recipients)
        message["Subject"] = " ".join(subject.split())
        message["Date"] = formatdate(localtime=False)
        message["Message-ID"] = make_msgid(domain=self._settings.sender.rsplit("@", 1)[-1])
        message["Auto-Submitted"] = "auto-generated"
        message["X-Papaia-Studio-App"] = app_slug
        footer = f"\n\n-- \nSent by the app {app_name} (version {version}) on papaia studio."
        message.set_content(text + footer, subtype="plain", charset="utf-8")
        for item in attachments:
            maintype, _, subtype = item.media_type.partition("/")
            message.add_attachment(
                item.content,
                maintype=maintype or "application",
                subtype=subtype or "octet-stream",
                filename=item.filename,
            )
        return message

    def _submit(self, message: EmailMessage) -> None:
        s = self._settings
        assert s.host is not None  # noqa: S101 - checked by enabled
        context = ssl.create_default_context(cafile=s.ca_file)
        # EHLO names the sender's domain: the default (``socket.getfqdn()``)
        # can block on reverse DNS and would reveal the container's host name.
        helo = (s.sender or "localhost").rsplit("@", 1)[-1]
        client: smtplib.SMTP
        if s.tls == "implicit":
            client = smtplib.SMTP_SSL(
                s.host, s.port, local_hostname=helo, timeout=s.timeout, context=context
            )
        else:
            client = smtplib.SMTP(s.host, s.port, local_hostname=helo, timeout=s.timeout)
        try:
            client.ehlo()
            if s.tls == "starttls":
                # STARTTLS is required: a relay that does not offer it gets nothing.
                client.starttls(context=context)
                client.ehlo()
            if s.username:
                client.login(s.username, s.password or "")
            client.send_message(message)
        finally:
            try:
                client.quit()
            except smtplib.SMTPException:
                client.close()

    async def send(self, message: EmailMessage, *, notice: bool = False) -> None:
        """Submit the message to the relay (in a worker thread).

        App mail needs ``PAPAIA_STUDIO_EGRESS_MAIL_ENABLED``; platform notices
        (``notice=True``) are switched separately and need only a relay.
        """
        if not (self.configured if notice else self.enabled):
            raise MailDeliveryError("mail delivery is disabled")
        try:
            await asyncio.to_thread(self._submit, message)
        except (smtplib.SMTPException, OSError, ssl.SSLError) as exc:
            raise MailDeliveryError(f"mail relay failed: {type(exc).__name__}") from exc


class EgressCounters(Protocol):
    """Per-target hourly counters shared by all replicas."""

    async def take(self, tenant: str, target: str, hour: datetime, limit: int) -> bool:
        """Count one delivery; ``False`` when the hour's limit is reached."""
        ...


class MemoryEgressCounters:
    """Process-local counters."""

    def __init__(self) -> None:
        self.counts: dict[tuple[str, str, datetime], int] = {}

    async def take(self, tenant: str, target: str, hour: datetime, limit: int) -> bool:
        """Count once if below the limit."""
        key = (tenant, target, hour)
        if self.counts.get(key, 0) >= limit:
            return False
        self.counts[key] = self.counts.get(key, 0) + 1
        return True


class PostgresEgressCounters:
    """Table ``gateway.egress_counters`` (migration 4)."""

    def __init__(self, pool: AsyncConnectionPool[Any]) -> None:
        self._pool = pool

    async def take(self, tenant: str, target: str, hour: datetime, limit: int) -> bool:
        """Atomic conditional increment (the row lock serialises replicas)."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                INSERT INTO gateway.egress_counters (tenant_id, target, hour, sent)
                VALUES (%s, %s, %s, 1)
                ON CONFLICT (tenant_id, target, hour) DO UPDATE
                SET sent = gateway.egress_counters.sent + 1
                WHERE gateway.egress_counters.sent < %s
                RETURNING sent
                """,
                (tenant, target, hour, limit),
            )
            row = await result.fetchone()
        return row is not None
