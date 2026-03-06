"""
api_client.py — IndicMeet AI HTTP API Wrapper

All calls to the FastAPI backend go through this module.
Each function raises requests.HTTPError on non-2xx responses.
"""
from __future__ import annotations

import io
import logging
from typing import Any

import requests

from config import settings

logger = logging.getLogger(__name__)

# ── Shared session ──────────────────────────────────────────────────────────

_session = requests.Session()
_session.headers.update({"Accept": "application/json"})


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _raise(resp: requests.Response) -> None:
    try:
        resp.raise_for_status()
    except requests.HTTPError as exc:
        detail = ""
        try:
            detail = resp.json().get("detail", "")
        except Exception:
            pass
        raise requests.HTTPError(detail or str(exc), response=resp) from exc


# ── Auth ────────────────────────────────────────────────────────────────────

def login(name: str, email: str, audio_bytes: bytes | None = None) -> dict[str, Any]:
    """
    POST /auth/login  →  {access_token, user_id, name, email, has_pronunciation}
    """
    data = {"name": name, "email": email}
    files: dict = {}
    if audio_bytes:
        files["pronunciation_audio"] = ("pronunciation.wav", io.BytesIO(audio_bytes), "audio/wav")

    resp = _session.post(
        f"{settings.api_base}/auth/login",
        data=data,
        files=files if files else None,
        timeout=30,
    )
    _raise(resp)
    return resp.json()


# ── Meetings ────────────────────────────────────────────────────────────────

def create_meeting(token: str, title: str, language: str = "ta-IN") -> dict[str, Any]:
    """POST /meetings/create"""
    resp = _session.post(
        f"{settings.api_base}/meetings/create",
        json={"title": title, "language": language},
        headers=_auth_headers(token),
        timeout=15,
    )
    _raise(resp)
    return resp.json()


def join_meeting(token: str, meeting_id: str) -> dict[str, Any]:
    """POST /meetings/join/{meeting_id}"""
    resp = _session.post(
        f"{settings.api_base}/meetings/join/{meeting_id.upper()}",
        headers=_auth_headers(token),
        timeout=15,
    )
    _raise(resp)
    return resp.json()


def get_meeting(token: str, meeting_id: str) -> dict[str, Any]:
    """GET /meetings/{meeting_id}"""
    resp = _session.get(
        f"{settings.api_base}/meetings/{meeting_id.upper()}",
        headers=_auth_headers(token),
        timeout=10,
    )
    _raise(resp)
    return resp.json()


def end_meeting(token: str, meeting_id: str) -> dict[str, Any]:
    """POST /meetings/{meeting_id}/end"""
    resp = _session.post(
        f"{settings.api_base}/meetings/{meeting_id.upper()}/end",
        headers=_auth_headers(token),
        timeout=15,
    )
    _raise(resp)
    return resp.json()


def list_my_meetings(token: str) -> list[dict[str, Any]]:
    """GET /meetings/"""
    resp = _session.get(
        f"{settings.api_base}/meetings/",
        headers=_auth_headers(token),
        timeout=10,
    )
    _raise(resp)
    return resp.json()


# ── Audio ───────────────────────────────────────────────────────────────────

def upload_audio_chunk(
    token: str,
    meeting_id: str,
    chunk_index: int,
    audio_bytes: bytes,
    language: str = "ta-IN",
    filename: str = "chunk.wav",
    requires_diarization: bool = False,
) -> dict[str, Any]:
    """POST /audio/upload-chunk"""
    resp = _session.post(
        f"{settings.api_base}/audio/upload-chunk",
        data={
            "meeting_id": meeting_id.upper(),
            "chunk_index": chunk_index,
            "language": language,
            "requires_diarization": str(requires_diarization).lower(),
        },
        files={"audio": (filename, io.BytesIO(audio_bytes), "audio/wav")},
        headers=_auth_headers(token),
        timeout=60,
    )
    _raise(resp)
    return resp.json()


# ── Intelligence ────────────────────────────────────────────────────────────

def get_transcript(token: str, meeting_id: str) -> list[dict[str, Any]]:
    """GET /meeting/{meeting_id}/transcript"""
    resp = _session.get(
        f"{settings.api_base}/meeting/{meeting_id.upper()}/transcript",
        headers=_auth_headers(token),
        timeout=15,
    )
    _raise(resp)
    return resp.json()


def get_summary(token: str, meeting_id: str) -> dict[str, Any]:
    """GET /meeting/{meeting_id}/summary"""
    resp = _session.get(
        f"{settings.api_base}/meeting/{meeting_id.upper()}/summary",
        headers=_auth_headers(token),
        timeout=15,
    )
    _raise(resp)
    return resp.json()


def get_action_items(token: str, meeting_id: str, regenerate: bool = False) -> dict[str, Any]:
    """GET /meeting/{meeting_id}/actions"""
    resp = _session.get(
        f"{settings.api_base}/meeting/{meeting_id.upper()}/actions",
        params={"regenerate": str(regenerate).lower()},
        headers=_auth_headers(token),
        timeout=30,
    )
    _raise(resp)
    return resp.json()


def update_action_item(token: str, meeting_id: str, action_id: int, status: str) -> dict[str, Any]:
    """PUT /meeting/{meeting_id}/actions/{action_id}"""
    resp = _session.put(
        f"{settings.api_base}/meeting/{meeting_id.upper()}/actions/{action_id}",
        json={"status": status},
        headers=_auth_headers(token),
        timeout=15,
    )
    _raise(resp)
    return resp.json()


def get_decisions(token: str, meeting_id: str) -> dict[str, Any]:
    """GET /meeting/{meeting_id}/decisions"""
    resp = _session.get(
        f"{settings.api_base}/meeting/{meeting_id.upper()}/decisions",
        headers=_auth_headers(token),
        timeout=30,
    )
    _raise(resp)
    return resp.json()


def chat(token: str, meeting_id: str, question: str, top_k: int = 5) -> dict[str, Any]:
    """POST /meeting/{meeting_id}/chat"""
    resp = _session.post(
        f"{settings.api_base}/meeting/{meeting_id.upper()}/chat",
        json={"question": question, "top_k": top_k},
        headers=_auth_headers(token),
        timeout=60,
    )
    _raise(resp)
    return resp.json()


def export_mom(token: str, meeting_id: str) -> dict[str, Any]:
    """GET /meeting/{meeting_id}/export"""
    resp = _session.get(
        f"{settings.api_base}/meeting/{meeting_id.upper()}/export",
        headers=_auth_headers(token),
        timeout=60,
    )
    _raise(resp)
    return resp.json()


def send_mom_email(token: str, meeting_id: str) -> dict[str, Any]:
    """POST /meeting/{meeting_id}/send-mom — email MoM to all participants"""
    resp = _session.post(
        f"{settings.api_base}/meeting/{meeting_id.upper()}/send-mom",
        headers=_auth_headers(token),
        timeout=30,
    )
    _raise(resp)
    return resp.json()


# ── Health ──────────────────────────────────────────────────────────────────

def health_check() -> dict[str, Any] | None:
    """GET /health — returns None if unreachable."""
    try:
        resp = _session.get(f"{settings.api_base}/health", timeout=5)
        resp.raise_for_status()
        return resp.json()
    except Exception:
        return None
