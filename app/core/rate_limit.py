"""Rate limiting (replaces `globalRateLimiter.ts` and `createRateLimiter.ts`).

- Every route gets `RATE_LIMIT_DEFAULT` (per client IP) through `SlowAPIMiddleware`.
- Stricter limits per route with the decorator. The route must accept `request: Request`.
  Routes with ids in their path use a shared limit (below), or each id gets its own count:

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
IMAGE_UPLOAD_LIMIT = "20/hour"  # profile images uploaded by one client

# For routes with ids in their path (/specs/{id}/...): `limiter.limit` counts per URL, so each
# specification would get its own allowance. These count per client across all of them, and
# across every route using the same decorator.
invitations_limit = limiter.shared_limit(SHARE_INVITE_LIMIT, scope="invitations")
exports_limit = limiter.shared_limit(EXPORT_LIMIT, scope="exports")
