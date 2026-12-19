"""Notificacions push a l'app (Expo Push Service)."""

import logging
from typing import Any, Protocol

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from inversio.models import Device

log = logging.getLogger(__name__)


class Notifier(Protocol):
    def notify(self, title: str, body: str, data: dict[str, Any] | None = None) -> None: ...


class ExpoNotifier:
    def __init__(self, session_factory: sessionmaker[Session], url: str):
        self.session_factory = session_factory
        self.url = url

    def notify(self, title: str, body: str, data: dict[str, Any] | None = None) -> None:
        with self.session_factory() as s:
            tokens = list(s.scalars(select(Device.token)))
        if not tokens:
            log.info("Notificació sense dispositius: %s — %s", title, body)
            return
        messages = [{"to": t, "title": title, "body": body, "data": data or {}, "sound": "default"} for t in tokens]
        try:
            httpx.post(self.url, json=messages, timeout=15).raise_for_status()
        except Exception as exc:  # una notificació fallida no ha d'aturar el bot
            log.warning("No s'ha pogut enviar la notificació: %s", exc)


class LogNotifier:
    def notify(self, title: str, body: str, data: dict[str, Any] | None = None) -> None:
        log.info("Notificació: %s — %s", title, body)
