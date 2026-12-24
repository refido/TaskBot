import pytest

from src.shared import privacy


@pytest.mark.parametrize("mask", [False, True])
def test_sanitize_text_preserves_redaction_order_and_digit_boundaries(
    monkeypatch, mask
):
    monkeypatch.setattr(privacy, "_private_values", set())
    monkeypatch.setattr(privacy, "_mask_nik", mask)
    privacy.register_private_values("dummy-long-value", "dummy-long")
    digits = "０１２３４５６７８９０１２３４５"
    displayed = "０１２３４５****０１２３４５" if mask else digits

    assert privacy.sanitize_text("dummy-long-value") == "<redacted>"
    assert privacy.sanitize_text(f"({digits})") == f"({displayed})"
    assert privacy.sanitize_text(digits[:-1]) == digits[:-1]
    assert privacy.sanitize_text(digits + "0") == digits + "0"
    assert privacy.sanitize_text("user@example.invalid") == "<redacted-email>"
    assert privacy.sanitize_text("PIN : user@example.invalid") == "PIN=<redacted>"
    assert privacy.sanitize_text("ToKeN=dummy-long-value") == "ToKeN=<redacted>"


def test_sanitize_text_reads_actual_characters_of_a_string_subclass():
    class CustomString(str):
        def __str__(self):
            return self

        def __contains__(self, item):
            return False

    assert (
        privacy.sanitize_text(CustomString("user@example.invalid"))
        == "<redacted-email>"
    )


@pytest.mark.parametrize("turn", ["first", "second"])
def test_a_registered_credential_is_forgotten_after_its_test(turn: str) -> None:
    """F792: a dummy PIN of one test redacted the synthetic IDs of a later one."""
    assert privacy.sanitize_text("fixture-pin-f792") == "fixture-pin-f792", turn
    privacy.register_private_values("fixture-pin-f792")
    assert privacy.sanitize_text("fixture-pin-f792") == "<redacted>"
