"""Rate limiting (replaces `globalRateLimiter.ts` and `createRateLimiter.ts`).

- Every route gets `RATE_LIMIT_DEFAULT` (per client IP) through `SlowAPIMiddleware`.
- Stricter limits per route with the decorator. The route must accept `request: Request`:

    @router.post("/login")
    @limiter.limit("10/15 minutes")
    async def login(request: Request, ...): ...

Counters live in Redis, so limits hold across multiple API instances.
"""

from slowapi import Limiter
from slowapi.util import get_remote_address

from app.core.config import settings

limiter = Limiter(
    key_func=get_remote_address,  # client IP (real IP behind a proxy via --proxy-headers)
    default_limits=[settings.RATE_LIMIT_DEFAULT],
    storage_uri=settings.rate_limit_storage_uri,
    enabled=settings.RATE_LIMIT_ENABLED,
)

# Named limits for sensitive endpoints
AUTH_LOGIN_LIMIT = "10/15 minutes"
AUTH_SIGNUP_LIMIT = "5/hour"
AUTH_EMAIL_LIMIT = "5/hour"  # resend verification, forgot password
AUTH_REFRESH_LIMIT = "60/minute"
SHARE_INVITE_LIMIT = "30/hour"  # invitation emails sent by one client
EXPORT_LIMIT = "60/hour"  # specification files built by one client
