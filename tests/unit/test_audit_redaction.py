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
