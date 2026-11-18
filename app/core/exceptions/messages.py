"""Client-safe messages per status code.

Used in production for non-operational errors, so internal details (SQL, table names,
stack traces) never reach the client.
"""

from http import HTTPStatus

_MESSAGES: dict[int, str] = {
    HTTPStatus.BAD_REQUEST: "The request was invalid.",
    HTTPStatus.UNAUTHORIZED: "Authentication is required or has failed.",
    HTTPStatus.PAYMENT_REQUIRED: "Payment is required to complete this request.",
    HTTPStatus.FORBIDDEN: "You do not have permission to perform this action.",
    HTTPStatus.NOT_FOUND: "The requested resource was not found.",
    HTTPStatus.CONFLICT: "The request conflicts with the current state of the resource.",
    HTTPStatus.REQUEST_ENTITY_TOO_LARGE: "The request or response is too large.",
    HTTPStatus.UNPROCESSABLE_ENTITY: "The request data is invalid.",
    HTTPStatus.TOO_MANY_REQUESTS: "Too many requests. Please try again later.",
    HTTPStatus.GATEWAY_TIMEOUT: "The request timed out. Please try again later.",
    HTTPStatus.SERVICE_UNAVAILABLE: (
        "The service is temporarily unavailable. Please try again later."
    ),
}

_DEFAULT = "Something went wrong. Please try again later."


def generic_message_for_status(status_code: int) -> str:
    return _MESSAGES.get(status_code, _DEFAULT)
