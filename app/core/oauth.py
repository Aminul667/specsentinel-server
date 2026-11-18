"""Google sign-in client (OpenID Connect, authorization code flow with PKCE)."""

from authlib.integrations.starlette_client import OAuth

from app.core.config import settings

GOOGLE_METADATA_URL = "https://accounts.google.com/.well-known/openid-configuration"

oauth = OAuth()
oauth.register(
    name="google",
    client_id=settings.GOOGLE_CLIENT_ID,
    client_secret=settings.GOOGLE_CLIENT_SECRET.get_secret_value(),
    server_metadata_url=GOOGLE_METADATA_URL,
    client_kwargs={"scope": "openid email profile", "code_challenge_method": "S256"},
)
