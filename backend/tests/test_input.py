"""Malformed client input is a 4xx, never a 500, and never hides a real defect (F-05)."""

from __future__ import annotations

import base64
import json

import pytest

from test_api import call, env, publish  # noqa: F401  (env is the moto fixture)


def send(api, path, body, b64=False, token=None, method="POST"):
    h = {"Authorization": f"Bearer {token}"} if token else {}
    r = api.handler({"rawPath": path, "requestContext": {"http": {"method": method}, "requestId": "req-input"},
                     "headers": h, "body": body, "isBase64Encoded": b64}, None)
    return r["statusCode"], json.loads(r["body"])


@pytest.fixture
def vol(env):  # noqa: F811
    publish()
    return env, call(env, "POST", "/sessions")[1]["token"]


GOOD = {"people": [{"category": "man", "needs": {"wheelchair": "no", "deaddiction": "no", "unwell": "no"}}],
        "pickup": {"lat": 28.6676, "lng": 77.2283}}


@pytest.mark.parametrize("path", ["/options", "/allocation/explore", "/referrals"])
@pytest.mark.parametrize("body,b64,code", [
    ("[" * 5000, False, "invalid_json"),                        # RecursionError inside json
    ('{"a":' * 9 + "1" + "}" * 9, False, "invalid_json"),       # valid JSON, deeper than any real request
    ("not base64!!", True, "invalid_body"),
    (base64.b64encode(b"\xff\xfe{}").decode(), True, "invalid_body"),  # base64 of invalid UTF-8
    ('{"x": NaN}', False, "invalid_json"),
    ('{"x": Infinity}', False, "invalid_json"),
    ("[]", False, "invalid_json"),
    ('{"x": 1', False, "invalid_json"),
])
def test_malformed_bodies_are_rejected_as_client_errors(vol, path, body, b64, code):
    api, token = vol
    status, payload = send(api, path, body, b64=b64, token=token)
    assert status == 400 and payload["error"]["code"] == code, payload
    assert payload["error"]["request_id"] == "req-input"
    assert "Traceback" not in json.dumps(payload) and "Error" not in payload["error"]["message"]


def test_valid_base64_body_still_works(vol):
    api, token = vol
    status, payload = send(api, "/options", base64.b64encode(json.dumps(GOOD).encode()).decode(), b64=True,
                           token=token)
    assert status == 200 and payload["options"], payload


def test_oversized_bodies_are_413(vol):
    api, token = vol
    assert send(api, "/options", json.dumps({"x": "a" * 20_001}), token=token)[0] == 413
    big = base64.b64encode(json.dumps({"x": "a" * 20_001}).encode()).decode()
    assert send(api, "/options", big, b64=True, token=token)[0] == 413


def test_real_application_defects_still_surface_as_500(vol, monkeypatch):
    api, token = vol

    def broken(*a, **k):
        raise KeyError("defect")

    monkeypatch.setattr(api, "options", broken)
    status, payload = send(api, "/options", json.dumps(GOOD), token=token)
    assert status == 500 and payload["error"]["code"] == "internal"
