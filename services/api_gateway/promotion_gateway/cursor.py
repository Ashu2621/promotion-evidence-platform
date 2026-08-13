import base64
import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import datetime

from promotion_gateway.errors import ApiError


@dataclass(frozen=True, slots=True)
class PacketCursor:
    updated_at: datetime
    public_id: str


class CursorCodec:
    def __init__(self, secret: str) -> None:
        self._secret = secret.encode("utf-8")

    def encode(self, cursor: PacketCursor) -> str:
        payload = json.dumps(
            {"v": 1, "updated_at": cursor.updated_at.isoformat(), "id": cursor.public_id},
            separators=(",", ":"),
        ).encode("utf-8")
        body = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
        signature = hmac.digest(self._secret, body.encode("ascii"), hashlib.sha256)
        encoded_signature = base64.urlsafe_b64encode(signature).decode("ascii").rstrip("=")
        return f"{body}.{encoded_signature}"

    def decode(self, value: str) -> PacketCursor:
        try:
            body, supplied_signature = value.split(".", 1)
            expected = hmac.digest(self._secret, body.encode("ascii"), hashlib.sha256)
            actual = base64.urlsafe_b64decode(
                supplied_signature + "=" * (-len(supplied_signature) % 4)
            )
            if not hmac.compare_digest(expected, actual):
                raise ValueError("signature mismatch")
            decoded = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
            payload = json.loads(decoded)
            if payload.get("v") != 1:
                raise ValueError("unknown version")
            return PacketCursor(
                updated_at=datetime.fromisoformat(str(payload["updated_at"])),
                public_id=str(payload["id"]),
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ApiError(
                status_code=400,
                code="INVALID_CURSOR",
                message="The pagination cursor is invalid or expired.",
            ) from exc
