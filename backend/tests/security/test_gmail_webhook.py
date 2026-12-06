import base64
import json

import pytest
from conftest import HOST, WEBHOOK_TOKEN

URL = "/api/webhooks/gmail"


NOTIFICATION = {"emailAddress": "inbox@example.com", "historyId": 31995}


def push(payload: dict | list | str = NOTIFICATION) -> dict:
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    data = base64.b64encode(raw.encode()).decode()
    return {"message": {"data": data, "messageId": "1"}, "subscription": "projects/p/s/s"}


def test_valid_notification_is_acknowledged(client):
    response = client.post(URL, params={"token": WEBHOOK_TOKEN}, json=push())

    assert response.status_code == 204


@pytest.mark.parametrize(
    "params", [{}, {"token": ""}, {"token": "wrong"}, {"token": WEBHOOK_TOKEN + "x"}]
)
def test_missing_or_wrong_token_is_refused(client, params):
    assert client.post(URL, params=params, json=push()).status_code == 401


def test_token_is_checked_before_the_body(client):
    assert client.post(URL, params={"token": "wrong"}, content=b"not json").status_code == 401


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"message": {}},
        {"message": {"data": "!!not base64!!"}},
        push("not json"),
        push({"historyId": 1}),
        push({"emailAddress": "inbox@example.com"}),
        push({"emailAddress": "inbox@example.com", "historyId": "1"}),
        push({"emailAddress": "inbox@example.com", "historyId": True}),
        push({"emailAddress": 5, "historyId": 1}),
        push([1, 2]),
    ],
)
def test_malformed_notification_is_a_bad_request(client, body):
    assert client.post(URL, params={"token": WEBHOOK_TOKEN}, json=body).status_code == 400


def test_non_json_body_is_a_bad_request(client):
    assert client.post(URL, params={"token": WEBHOOK_TOKEN}, content=b"\xff\x00").status_code == 400


def test_oversized_body_is_refused(client):
    response = client.post(URL, params={"token": WEBHOOK_TOKEN}, content=b"x" * 20000)

    assert response.status_code == 413


def test_only_post_is_allowed(client):
    assert client.get(URL, params={"token": WEBHOOK_TOKEN}).status_code == 405


def test_missing_token_setting_is_an_error(sessions, monkeypatch):
    from core.config import MissingSettingError
    from main import create_app

    monkeypatch.setenv("PUBLIC_URL", f"http://{HOST}")
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", HOST)
    monkeypatch.delenv("GMAIL_WEBHOOK_TOKEN", raising=False)
    with pytest.raises(MissingSettingError, match="GMAIL_WEBHOOK_TOKEN"):
        create_app()
