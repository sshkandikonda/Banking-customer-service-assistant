from app.redaction import mask, redact


def test_valid_card_number_is_masked_to_last_four():
    assert mask("my card 4111 1111 1111 1111 was charged") == "my card [card ending 1111] was charged"


def test_long_account_number_is_masked():
    assert "123456789012" not in mask("account 123456789012")


def test_otp_and_cvv_are_removed():
    masked = mask("OTP is 482913 and cvv: 123")
    assert "482913" not in masked and "123" not in masked


def test_dates_and_short_numbers_survive_masking():
    assert mask("debit of 890 on 2026-11-10") == "debit of 890 on 2026-11-10"


def test_redact_removes_what_the_third_party_must_not_see():
    text = "Priya Shah, balance 84,250.75 on acc_1, email priya.shah@example.com, card ending 4821"
    redacted = redact(text, names=("Priya Shah",))
    for secret in ("Priya", "Shah", "84,250.75", "acc_1", "priya.shah@example.com", "4821"):
        assert secret not in redacted
