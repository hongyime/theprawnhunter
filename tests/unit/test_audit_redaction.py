"""Tests for credential redaction in audit logging — the last line of defence
against raw bot tokens reaching logs or the audit_logs table."""
import pytest

from app.core.audit import _redact_details

TOKEN = "123456789:" + "A" * 35


def test_plain_token_is_redacted():
    assert _redact_details({"token": TOKEN}) == {"token": "<redacted>"}


def test_token_inside_sentence_is_redacted():
    value = f"checked {TOKEN} against api.telegram.org"

    assert _redact_details({"detail": value})["detail"] == "checked <redacted> against api.telegram.org"


def test_bot_url_is_redacted():
    value = f"GET https://api.telegram.org/bot{TOKEN}/getMe"

    assert _redact_details({"url": value})["url"] == "GET https://api.telegram.org/bot<redacted>/getMe"


def test_url_encoded_token_is_redacted():
    value = f"https://api.telegram.org/bot{TOKEN.replace(':', '%3A')}/sendMessage"

    assert _redact_details({"url": value})["url"] == "https://api.telegram.org/bot<redacted>/sendMessage"


@pytest.mark.parametrize(
    "value",
    [
        "1234567:" + "A" * 35,   # bot id too short
        "1234567890123456:" + "A" * 35,  # bot id too long
        "123456789:" + "A" * 34,  # secret too short
        "123456789:" + "A" * 36,  # secret too long
        "not-a-token",
        "",
    ],
)
def test_non_token_shapes_are_preserved(value):
    assert _redact_details({"value": value})["value"] == value


def test_nested_dict_and_list_are_redacted():
    details = {
        "outer": {"token": TOKEN, "note": "keep"},
        "items": [TOKEN, 7, {"nested": TOKEN}],
    }

    assert _redact_details(details) == {
        "outer": {"token": "<redacted>", "note": "keep"},
        "items": ["<redacted>", 7, {"nested": "<redacted>"}],
    }


def test_keys_are_not_modified():
    assert _redact_details({TOKEN: "value"}) == {TOKEN: "value"}


def test_non_string_values_pass_through():
    details = {"n": 1, "ok": True, "none": None, "float": 1.5}

    assert _redact_details(details) == details


def test_empty_and_none_produce_empty_dict():
    assert _redact_details({}) == {}
    assert _redact_details(None) == {}


# Additional redaction patterns for hardening
def test_token_in_query_parameter_is_redacted():
    """Tokens in URL query params must be redacted."""
    value = f"https://example.com/callback?token={TOKEN}&id=123"
    result = _redact_details({"url": value})["url"]
    assert TOKEN not in result
    assert "<redacted>" in result


def test_token_in_json_like_string_is_redacted():
    """Tokens in JSON-like strings embedded in messages must be redacted."""
    value = f'{{"bot_token":"{TOKEN}","name":"test"}}'
    result = _redact_details({"payload": value})["payload"]
    assert TOKEN not in result
    assert "<redacted>" in result


def test_multiple_tokens_in_one_string_are_all_redacted():
    """All tokens in a string must be redacted, not just the first."""
    value = f"bot1={TOKEN} bot2={TOKEN}"
    result = _redact_details({"msg": value})["msg"]
    assert TOKEN not in result
    assert result.count("<redacted>") == 2


def test_token_with_lowercase_url_encoding_is_redacted():
    """URL-encoded colon with lowercase hex must be redacted."""
    token_url = f"bot{TOKEN.replace(':', '%3a')}"
    value = f"https://api.telegram.org/{token_url}/getMe"
    result = _redact_details({"url": value})["url"]
    assert "bot<redacted>" in result


def test_token_adjacent_to_punctuation_is_redacted():
    """Tokens adjacent to punctuation must be fully redacted."""
    value = f"token={TOKEN},next=value"
    result = _redact_details({"msg": value})["msg"]
    assert TOKEN not in result
    assert "<redacted>" in result


def test_token_ending_in_dash_is_redacted():
    # A trailing '-' is a non-word char, so a `\b` suffix missed these tokens.
    value = "123456789:" + "A" * 34 + "-"
    assert _redact_details({"t": value})["t"] == "<redacted>"


def test_token_at_string_boundaries():
    """Tokens at start/end of string must be redacted."""
    assert _redact_details({"s": TOKEN})["s"] == "<redacted>"
    assert _redact_details({"s": f"prefix {TOKEN}"})["s"] == "prefix <redacted>"
    assert _redact_details({"s": f"{TOKEN} suffix"})["s"] == "<redacted> suffix"
