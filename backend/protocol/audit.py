"""Audit jurnali va audio yaxlitligi (SHA-256)."""
from __future__ import annotations

import hashlib
from pathlib import Path

from .models import AuditEvent


def log(rec, user, action, utterance=None, before=None, after=None):
    return AuditEvent.objects.create(
        recording=rec, user=user if (user and user.is_authenticated) else None, action=action,
        utterance=utterance, before=before, after=after,
    )


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()
