"""Delivery of platform notices composed by the control plane (M8, ADR-0056).

The works-council digest is composed by the control plane, which has no
network path to a mail relay. The gateway already has one (S12), so it claims
composed mails over the internal API, submits them with the same SMTP
transport (STARTTLS or implicit TLS, certificate validation, fixed sender) and
reports each outcome. The control plane leases every mail to one caller with
``SKIP LOCKED``, so several gateway replicas never send the same mail.

Logs and reports never contain addresses, subjects or relay answers: a relay
error message often quotes the recipient.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from papaia_studio_gateway.controlplane import ControlPlaneClient, ControlPlaneError
from papaia_studio_gateway.halt import Effect, HaltGuard
from papaia_studio_gateway.mail import MailDeliveryError, Mailer

__all__ = ["NOTICE_KIND", "NoticeMailRelay"]

_LOG = logging.getLogger("papaia_studio.gateway.notices")

#: ``X-Papaia-Studio-Notice`` of the works-council digest.
NOTICE_KIND = "works-council-digest"


@dataclass(frozen=True, slots=True)
class RelayResult:
    """Outcome of one relay run (for tests and the log)."""

    claimed: int = 0
    delivered: int = 0
    failed: int = 0


class NoticeMailRelay:
    """Claims notices from the control plane and submits them."""

    def __init__(
        self,
        control_plane: ControlPlaneClient,
        mailer: Mailer,
        batch: int = 20,
        *,
        halt: HaltGuard | None = None,
    ) -> None:
        self._control_plane = control_plane
        self._mailer = mailer
        self._batch = batch
        self._halt = halt if halt is not None else HaltGuard()

    async def run_once(self) -> RelayResult:
        """Claim one batch, deliver it and report every outcome."""
        if not self._mailer.configured:
            return RelayResult()
        if self._halt.stops(Effect.DELIVERY) is not None:
            # Nothing is claimed during a halt or an update of the platform: the
            # notices stay queued in the control plane and go out once afterwards.
            return RelayResult()
        try:
            mails = await self._control_plane.claim_notice_mails(self._batch)
        except ControlPlaneError:
            _LOG.warning("notice mails could not be claimed")
            return RelayResult()
        delivered = failed = 0
        for mail in mails:
            if self._halt.stops(Effect.DELIVERY) is not None:
                # Set while this batch went out: the rest is not reported, so
                # its lease runs out and the control plane hands it out again.
                break
            ok = True
            try:
                message = self._mailer.build_notice(
                    recipient=mail.to, subject=mail.subject, text=mail.text, kind=NOTICE_KIND
                )
                await self._mailer.send(message, notice=True)
            except (MailDeliveryError, ValueError) as exc:
                ok = False
                # The exception text names only the exception type (mail.py).
                _LOG.warning("notice mail not delivered", extra={"error": type(exc).__name__})
            try:
                await self._control_plane.report_notice_mail(mail.id, delivered=ok)
            except ControlPlaneError:
                # The lease runs out and the mail is handed out again: at least once.
                _LOG.warning("notice mail outcome could not be reported")
            if ok:
                delivered += 1
            else:
                failed += 1
        return RelayResult(claimed=len(mails), delivered=delivered, failed=failed)
