"""Signed demo sessions (DECISIONS D-07).

A token is ``base64url(payload).base64url(hmac_sha256(payload))``. The payload
names a workspace and a role. Every stored referral, hold and caretaker action
is keyed by workspace, so two demo sessions never see each other's data.
The signing key lives in SSM Parameter Store (SecureString) and never reaches
the browser.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass

ROLES = ("volunteer", "caretaker")
SESSION_SECONDS = 12 * 3600


class AuthError(Exception):
    pass


@dataclass(frozen=True)
class Session:
    workspace: str
    role: str
    expires: int


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


_key_cache: bytes | None = None


def signing_key() -> bytes:
    """Key from env (tests/local) or SSM (deployed), cached per container."""
    global _key_cache
    if _key_cache is None:
        if os.environ.get("SESSION_KEY"):
            _key_cache = os.environ["SESSION_KEY"].encode()
        else:
            import boto3

            name = os.environ["SESSION_KEY_PARAM"]
            resp = boto3.client("ssm").get_parameter(Name=name, WithDecryption=True)
            _key_cache = resp["Parameter"]["Value"].encode()
    return _key_cache


def new_workspace() -> str:
    return "ws_" + secrets.token_urlsafe(12)


def issue(workspace: str, role: str, now: float | None = None, key: bytes | None = None) -> str:
    if role not in ROLES:
        raise ValueError(role)
    payload = {"ws": workspace, "role": role, "exp": int((now or time.time()) + SESSION_SECONDS)}
    body = _b64(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    sig = _b64(hmac.new(key or signing_key(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def verify(token: str | None, role: str | None = None, now: float | None = None, key: bytes | None = None) -> Session:
    if not token:
        raise AuthError("missing session")
    try:
        body, sig = token.split(".", 1)
        want = _b64(hmac.new(key or signing_key(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, want):
            raise AuthError("bad signature")
        p = json.loads(_unb64(body))
    except (ValueError, json.JSONDecodeError) as e:
        raise AuthError("malformed session") from e
    if p.get("exp", 0) < (now or time.time()):
        raise AuthError("session expired")
    if p.get("role") not in ROLES or not str(p.get("ws", "")).startswith("ws_"):
        raise AuthError("malformed session")
    if role and p["role"] != role:
        raise AuthError(f"{role} session required")
    return Session(p["ws"], p["role"], p["exp"])
