"""The application error to raise from services and dependencies.

    raise AppError(404, "Spec not found")

Operational errors (the default) are expected failures whose message is safe to show
to the client. Pass `is_operational=False` for internal failures; in production their
message is replaced with a generic one.
"""


class AppError(Exception):
    def __init__(self, status_code: int, message: str, *, is_operational: bool = True) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.is_operational = is_operational
