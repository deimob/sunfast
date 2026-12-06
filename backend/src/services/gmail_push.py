"""Gmail push notifications: check the shared secret and read the Pub/Sub envelope."""

import base64
import binascii
import hmac
import json
from dataclasses import dataclass


class InvalidNotification(ValueError):
    """The body is not a Gmail notification wrapped in a Pub/Sub push message."""


@dataclass(frozen=True)
class GmailNotification:
    email_address: str
    history_id: int


def token_matches(supplied: str, expected: str) -> bool:
    """Compare in constant time; an empty supplied token never matches."""
    return bool(supplied) and hmac.compare_digest(supplied.encode(), expected.encode())


def parse_notification(body: bytes) -> GmailNotification:
    """Read `{"message": {"data": <base64 of {"emailAddress", "historyId"}>}}`."""
    try:
        data = json.loads(body)["message"]["data"]
        payload = json.loads(base64.b64decode(data, validate=True))
        email_address, history_id = payload["emailAddress"], payload["historyId"]
    except (ValueError, KeyError, TypeError, binascii.Error) as error:
        raise InvalidNotification("Not a Gmail push notification") from error
    if not isinstance(email_address, str) or not email_address:
        raise InvalidNotification("Missing emailAddress")
    if isinstance(history_id, bool) or not isinstance(history_id, int):
        raise InvalidNotification("Missing historyId")
    return GmailNotification(email_address, history_id)
