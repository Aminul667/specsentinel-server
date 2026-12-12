"""SMTP_FROM is checked at startup, so a badly written sender fails loudly, not every email."""

import pytest

from app.core.config import sender_address


@pytest.mark.parametrize(
    "value",
    ["SpecSentinel <no-reply@example.com>", "no-reply@example.com", '"Spec, Sentinel" <a@b.co>'],
)
def test_a_valid_sender_is_kept(value: str) -> None:
    assert sender_address(value) == value


@pytest.mark.parametrize("quote", ['"', "'"])
def test_quotes_around_the_whole_value_are_dropped(quote: str) -> None:
    # A host's settings page (Vercel) keeps the quotes a .env file would strip
    value = f"{quote}SpecSentinel <no-reply@example.com>{quote}"
    assert sender_address(value) == "SpecSentinel <no-reply@example.com>"


@pytest.mark.parametrize(
    "value",
    ["SpecSentinel no-reply@example.com", "SpecSentinel", "<no-reply>", ""],
)
def test_a_badly_written_sender_is_refused(value: str) -> None:
    with pytest.raises(ValueError, match="SMTP_FROM must be"):
        sender_address(value)
