"""Tiny fixed-window limiter on the Django cache, for login and 2FA attempts."""
from django.conf import settings
from django.core.cache import cache


def _key(scope: str, ident: str) -> str:
    return f"rl:{scope}:{ident}"


def blocked(scope: str, *idents: str) -> bool:
    limit, _ = settings.LOGIN_RATE_LIMIT
    return any((cache.get(_key(scope, i)) or 0) >= limit for i in idents if i)


def hit(scope: str, *idents: str) -> None:
    _, window = settings.LOGIN_RATE_LIMIT
    for i in idents:
        if not i:
            continue
        k = _key(scope, i)
        if cache.add(k, 1, window):
            continue
        try:
            cache.incr(k)
        except ValueError:
            cache.set(k, 1, window)


def reset(scope: str, *idents: str) -> None:
    for i in idents:
        if i:
            cache.delete(_key(scope, i))
