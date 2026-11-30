"""FCM HTTP v1 (``projects/{id}/messages:send``) with a service-account OAuth token.

The service-account JSON (``FCM_CREDENTIALS``) signs an RS256 JWT for the
``firebase.messaging`` scope. The JWT is exchanged at the account's ``token_uri``, and the
access token is reused until a minute before it expires (or a 401 drops it).

Responses:
- 200: sent, with the message ``name`` as the provider reference.
- ``UNREGISTERED`` (404): the token is invalid and is invalidated by the caller.
- 429, 5xx or a network error: ``PushError``, retried later.
- Any other 4xx: ``PushRejectedError``.

Calls go through the Redis circuit breaker ``fcm``.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

import httpx
import jwt

from app.core.http_client import make_http_client
from app.core.redis import get_redis
from app.core.resilience import CircuitBreaker
from app.core.settings import Settings
from app.modules.plan.internal.push.base import (
    PushError,
    PushMessage,
    PushRejectedError,
    PushResult,
)

SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
SEND_URL = "https://fcm.googleapis.com/v1/projects/{project}/messages:send"
TOKEN_URI = "https://oauth2.googleapis.com/token"  # noqa: S105  (a URL, not a secret)
GRANT = "urn:ietf:params:oauth:grant-type:jwt-bearer"
TIMEOUT_S = 5.0
LIFETIME_S = 3600


def _error_code(response: httpx.Response) -> str | None:
    try:
        details = response.json().get("error", {}).get("details", [])
    except ValueError:
        return None
    return next((d.get("errorCode") for d in details if isinstance(d, dict) and d.get("errorCode")),
                None)  # fmt: skip


@dataclass
class FcmPushProvider:
    settings: Settings
    client: httpx.AsyncClient = field(default_factory=lambda: make_http_client(timeout_s=TIMEOUT_S))
    breaker: CircuitBreaker | None = None
    clock: Any = time.time
    name: str = "fcm"
    _token: tuple[str, float] | None = None

    def _account(self) -> dict[str, Any]:
        account: dict[str, Any] = json.loads(self.settings.fcm_credentials.get_secret_value())
        return account

    async def _access_token(self) -> str:
        now = self.clock()
        if self._token is not None and self._token[1] - 60 > now:
            return self._token[0]
        account = self._account()
        uri = account.get("token_uri", TOKEN_URI)
        claims = {"iss": account["client_email"], "scope": SCOPE, "aud": uri,
                  "iat": int(now), "exp": int(now) + LIFETIME_S}  # fmt: skip
        assertion = jwt.encode(claims, account["private_key"], algorithm="RS256")
        try:
            response = await self.client.post(
                uri, data={"grant_type": GRANT, "assertion": assertion}
            )
        except httpx.HTTPError as exc:
            raise PushError(f"fcm token endpoint unreachable: {type(exc).__name__}") from None
        if response.status_code != 200:
            raise PushError(f"fcm token endpoint returned {response.status_code}")
        body = response.json()
        self._token = (body["access_token"], now + int(body.get("expires_in", LIFETIME_S)))
        return self._token[0]

    def _breaker(self) -> CircuitBreaker:
        if self.breaker is None:
            self.breaker = CircuitBreaker("fcm", get_redis())
        return self.breaker

    async def send(self, message: PushMessage) -> PushResult:
        return await self._breaker().call(lambda: self._send(message, retry_auth=True))

    async def _send(self, message: PushMessage, *, retry_auth: bool) -> PushResult:
        url = SEND_URL.format(project=self.settings.fcm_project_id)
        body = {"message": {"token": message.token, "data": message.data,
                            "notification": {"title": message.title, "body": message.body}}}  # fmt: skip
        headers = {"Authorization": f"Bearer {await self._access_token()}"}
        try:
            response = await self.client.post(url, json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise PushError(f"fcm unreachable: {type(exc).__name__}") from None
        status = response.status_code
        if status == 200:
            return PushResult("sent", response.json().get("name"))
        if status == 401 and retry_auth:
            self._token = None
            return await self._send(message, retry_auth=False)
        if _error_code(response) == "UNREGISTERED" or status == 404:
            return PushResult("token_invalid")
        if status == 429 or status >= 500:
            raise PushError(f"fcm returned {status}")
        raise PushRejectedError(f"fcm returned {status} ({_error_code(response) or 'no code'})")
