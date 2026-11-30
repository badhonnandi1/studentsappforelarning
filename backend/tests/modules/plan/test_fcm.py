"""The FCM HTTP v1 adapter against a mock transport: the OAuth exchange, send, 401 refresh,
UNREGISTERED, retryable and final errors."""

from __future__ import annotations

import json

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import SecretStr
from redis.asyncio import Redis

from app.core.resilience import CircuitBreaker
from app.core.settings import Settings
from app.modules.plan.internal.push.base import PushError, PushMessage, PushRejectedError
from app.modules.plan.internal.push.fcm import SCOPE, FcmPushProvider

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PEM = KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                        serialization.NoEncryption()).decode()  # fmt: skip
ACCOUNT = {"client_email": "push@example.iam.gserviceaccount.com", "private_key": PEM,
           "token_uri": "https://oauth2.example/token"}  # fmt: skip
MESSAGE = PushMessage("device-token", "Title", "Body", {"notification_id": "n1"})


def provider(
    replies: list[httpx.Response], seen: list[httpx.Request], redis: Redis
) -> FcmPushProvider:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return replies.pop(0)

    settings = Settings(_env_file=None, push_backend="fcm", fcm_project_id="demo",
                        fcm_credentials=SecretStr(json.dumps(ACCOUNT)))  # fmt: skip
    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return FcmPushProvider(settings, client=client, clock=lambda: 1_000_000.0,
                           breaker=CircuitBreaker("fcm_test", redis, min_calls=50))  # fmt: skip


def token(value: str = "at-1") -> httpx.Response:
    return httpx.Response(200, json={"access_token": value, "expires_in": 3600})


def fcm_error(status: int, code: str | None = None) -> httpx.Response:
    details = [{"@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError", "errorCode": code}]
    return httpx.Response(
        status, json={"error": {"code": status, "details": details if code else []}}
    )


async def test_sends_with_a_signed_assertion_and_reuses_the_token(app_redis: Redis) -> None:
    seen: list[httpx.Request] = []
    ok = httpx.Response(200, json={"name": "projects/demo/messages/1"})
    fcm = provider([token(), ok, httpx.Response(200, json={"name": "m2"})], seen, app_redis)
    result = await fcm.send(MESSAGE)
    assert (result.status, result.provider_ref) == ("sent", "projects/demo/messages/1")
    await fcm.send(MESSAGE)
    assert [str(r.url) for r in seen] == [
        "https://oauth2.example/token",
        "https://fcm.googleapis.com/v1/projects/demo/messages:send",
        "https://fcm.googleapis.com/v1/projects/demo/messages:send"]  # fmt: skip
    form = dict(x.split("=", 1) for x in seen[0].content.decode().split("&"))
    claims = jwt.decode(form["assertion"], KEY.public_key(), algorithms=["RS256"],
                        audience="https://oauth2.example/token", options={"verify_exp": False})  # fmt: skip
    assert (claims["iss"], claims["scope"]) == (ACCOUNT["client_email"], SCOPE)
    sent = json.loads(seen[1].content)["message"]
    assert sent == {"token": "device-token", "data": {"notification_id": "n1"},
                    "notification": {"title": "Title", "body": "Body"}}  # fmt: skip
    assert seen[1].headers["Authorization"] == "Bearer at-1"


async def test_error_mapping(app_redis: Redis) -> None:
    seen: list[httpx.Request] = []
    replies = [token(), fcm_error(404, "UNREGISTERED"), fcm_error(401), token("at-2"),
               httpx.Response(200, json={"name": "m"}), fcm_error(503), fcm_error(400, "INVALID_ARGUMENT")]  # fmt: skip
    fcm = provider(replies, seen, app_redis)
    assert (await fcm.send(MESSAGE)).status == "token_invalid"
    assert (await fcm.send(MESSAGE)).status == "sent"  # 401: a new token, then the retry
    assert seen[-1].headers["Authorization"] == "Bearer at-2"
    with pytest.raises(PushError):
        await fcm.send(MESSAGE)
    with pytest.raises(PushRejectedError):
        await fcm.send(MESSAGE)
    assert "device-token" not in repr(seen[-1].headers)
