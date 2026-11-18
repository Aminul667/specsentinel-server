"""The application error to raise from services and dependencies.

    raise AppError(404, "Spec not found")

Operational errors (the default) are expected failures whose message is safe to show
to the client. Pass `is_operational=False` for internal failures; in production their
message is replaced with a generic one. Pass `code=` when the frontend needs to
react to this specific error (see ERROR_CODES in app/shared/schemas.py).
"""


class AppError(Exception):
    def __init__(
        self,
        status_code: int,
        message: str,
        *,
        is_operational: bool = True,
        code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.is_operational = is_operational
        # Stable identifier the frontend can branch on (e.g. "email_not_verified");
        # messages are for people and may change.
        self.code = code
