import io
import json
from urllib.error import URLError

import pytest

import app as smartmail

RESULT = {
    "classification": "PHISHING", "risk_level": "HIGH", "confidence": 0.8,
    "summary": "A fictional account-verification request.",
    "reason": "The message requests credentials and invents a deadline.",
    "indicators": ["Credential request", "Urgency"],
    "recommended_action": "Open the service through its official website instead.",
}
EMAIL = "Subject: Verify your account\nThis is a fictional test message."


def provider_response(result):
    return io.BytesIO(json.dumps({"candidates": [{
        "finishReason": "STOP",
        "content": {"parts": [{"text": json.dumps(result)}]},
    }]}).encode())


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(smartmail, "API_KEY", "test-key-only")
    return smartmail.app.test_client()


def test_gemini_request_and_api_contract(client, monkeypatch):
    def fake_open(req, timeout):
        assert req.get_method() == "POST"
        assert req.full_url.endswith("/gemini-3.5-flash-lite:generateContent")
        assert req.get_header("X-goog-api-key") == "test-key-only"
        assert "test-key-only" not in req.full_url
        payload = json.loads(req.data)
        assert "untrusted data" in payload["systemInstruction"]["parts"][0]["text"]
        assert EMAIL in payload["contents"][0]["parts"][0]["text"]
        assert payload["generationConfig"]["responseMimeType"] == "application/json"
        assert payload["generationConfig"]["responseJsonSchema"] == smartmail.SCHEMA
        return provider_response(RESULT)
    monkeypatch.setattr(smartmail, "urlopen", fake_open)
    res = client.post("/api/analyze", json={"email_text": EMAIL})
    assert res.status_code == 200 and res.json == RESULT


def test_form_renders_result(client, monkeypatch):
    monkeypatch.setattr(smartmail, "urlopen", lambda *a, **k: provider_response(RESULT))
    assert client.get("/").status_code == 200
    res = client.post("/", data={"email_text": EMAIL})
    assert res.status_code == 200
    assert b"PHISHING" in res.data and b"Credential request" in res.data


def test_invalid_provider_response(client, monkeypatch):
    monkeypatch.setattr(smartmail, "urlopen", lambda *a, **k: provider_response({"classification": "UNKNOWN"}))
    assert client.post("/api/analyze", json={"email_text": EMAIL}).status_code == 502


def test_provider_error(client, monkeypatch):
    def fail(*a, **k):
        raise URLError("offline")
    monkeypatch.setattr(smartmail, "urlopen", fail)
    assert client.post("/api/analyze", json={"email_text": EMAIL}).status_code == 502


def test_missing_key(client, monkeypatch):
    monkeypatch.setattr(smartmail, "API_KEY", "")
    assert client.get("/health").json == {"status": "ok", "api_configured": False}
    assert client.post("/api/analyze", json={"email_text": EMAIL}).status_code == 503


@pytest.mark.parametrize("value", [[], ["email"], "email", {"email_text": " "}])
def test_bad_input(client, value):
    assert client.post("/api/analyze", json=value).status_code == 400
