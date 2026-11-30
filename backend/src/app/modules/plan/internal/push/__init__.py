"""The process-wide push provider, chosen by ``PUSH_BACKEND``."""

from __future__ import annotations

from app.core.settings import get_settings
from app.modules.plan.internal.push.base import PushProvider
from app.modules.plan.internal.push.fake import FakePushProvider
from app.modules.plan.internal.push.fcm import FcmPushProvider

_provider: PushProvider | None = None


def provider() -> PushProvider:
    global _provider
    if _provider is None:
        settings = get_settings()
        _provider = (
            FakePushProvider() if settings.push_backend == "fake" else FcmPushProvider(settings)
        )
    return _provider


def use_provider(replacement: PushProvider | None) -> None:
    global _provider
    _provider = replacement
