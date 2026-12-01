"""Property-based invariants for token, media, redaction and retry parsing."""

from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.audit import _redact_details
from app.core.db_retry import _is_transient_db_error
from app.domain.media import bot_api_media_info
from app.domain.tokens import (
    _looks_binary,
    extract_tokens_and_chat_ids,
    is_valid_telegram_token,
    sweep_text_for_tokens,
)

ALLOWED = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-"
HEX = set("0123456789abcdefABCDEF")

valid_bot_id = st.integers(min_value=10**7, max_value=10**15 - 1).map(str)
valid_secret = st.text(alphabet=ALLOWED, min_size=35, max_size=35).filter(
    lambda secret: not set(secret) <= HEX
)
valid_token = st.builds(lambda bot_id, secret: f"{bot_id}:{secret}", valid_bot_id, valid_secret)

PROPERTY_SETTINGS = settings(max_examples=60, deadline=None)


@PROPERTY_SETTINGS
@given(valid_token)
def test_generated_valid_tokens_are_accepted(token):
    assert is_valid_telegram_token(token) is True


@PROPERTY_SETTINGS
@given(valid_bot_id, st.text(alphabet=ALLOWED, min_size=1, max_size=34))
def test_wrong_secret_length_is_rejected(bot_id, secret):
    assert is_valid_telegram_token(f"{bot_id}:{secret}") is False


@PROPERTY_SETTINGS
@given(st.from_regex(r"0[0-9]{7,14}", fullmatch=True), valid_secret)
def test_leading_zero_bot_id_is_rejected(bot_id, secret):
    assert is_valid_telegram_token(f"{bot_id}:{secret}") is False


@PROPERTY_SETTINGS
@given(
    valid_bot_id,
    st.text(alphabet="0123456789abcdefABCDEF", min_size=35, max_size=35),
)
def test_pure_hex_secret_is_rejected(bot_id, secret):
    assert is_valid_telegram_token(f"{bot_id}:{secret}") is False


@PROPERTY_SETTINGS
@given(st.text(min_size=5, max_size=40))
def test_missing_or_extra_colons_are_rejected(token_body):
    assert is_valid_telegram_token(token_body.replace(":", "")) is False
    assert is_valid_telegram_token(f"{token_body}:{token_body}") is False


@PROPERTY_SETTINGS
@given(valid_token)
def test_fernet_lookalike_is_rejected(token):
    assert is_valid_telegram_token(f"gAAAA{token}") is False


@PROPERTY_SETTINGS
@given(valid_token, st.integers(min_value=-10**15, max_value=10**15))
def test_extraction_finds_surrounded_token_and_chat_id(token, chat_id):
    text = f"prefix {token} suffix chat_id={chat_id}"

    results = extract_tokens_and_chat_ids(text)

    assert [item["token"] for item in results] == [token]
    assert results[0]["chat_id"] == str(chat_id)


@PROPERTY_SETTINGS
@given(valid_token)
def test_sweep_preserves_token_and_source(token):
    text = f"prefix {token} suffix chat_id=-1001234567890"

    results = sweep_text_for_tokens(text, "synthetic")

    assert len(results) == 1
    assert results[0]["token"] == token
    assert results[0]["chat_id"] == "-1001234567890"
    assert results[0]["source"] == "synthetic"
    assert set(results[0]) == {"token", "chat_id", "context", "source"}
    assert token in results[0]["context"]


def test_sweep_ignores_empty_input():
    assert sweep_text_for_tokens("", "synthetic") == []
    assert sweep_text_for_tokens("   ", "synthetic") == []


@PROPERTY_SETTINGS
@given(valid_token)
def test_sweep_respects_byte_limit(token):
    text = (" " * 100) + token

    assert sweep_text_for_tokens(text, "synthetic", max_bytes=50) == []


@PROPERTY_SETTINGS
@given(st.text(alphabet="abc def\n", min_size=1, max_size=200))
def test_plain_text_is_not_binary(text):
    assert _looks_binary(text) is False


def test_control_heavy_text_is_binary():
    assert _looks_binary("\x00" * 100) is True


@PROPERTY_SETTINGS
@given(st.text(alphabet=ALLOWED, min_size=1, max_size=20))
def test_photo_beats_other_media_keys(file_id):
    payload = {"photo": [{"file_id": file_id}], "document": {"file_id": "doc"}}

    media_type, meta = bot_api_media_info(payload)

    assert media_type == "photo"
    assert meta["file_id"] == file_id


@PROPERTY_SETTINGS
@given(st.text(alphabet=ALLOWED, min_size=1, max_size=20))
def test_document_metadata_is_copied(file_id):
    payload = {"document": {"file_id": file_id, "mime_type": "application/pdf"}}

    media_type, meta = bot_api_media_info(payload)

    assert media_type == "document"
    assert meta["file_id"] == file_id
    assert meta["mime"] == "application/pdf"


@PROPERTY_SETTINGS
@given(st.dictionaries(st.text(max_size=8), st.integers(), max_size=5))
def test_non_media_payload_is_text(payload):
    payload = {key: value for key, value in payload.items() if key not in {"photo", "document"}}

    media_type, meta = bot_api_media_info(payload)

    assert media_type == "text"
    assert meta == {"source": "bot_api"}


@PROPERTY_SETTINGS
@given(st.text(min_size=1, max_size=200))
def test_strings_without_tokens_survive_redaction(text):
    if any(part.isdigit() and ":" in part for part in text.split()):
        return
    assert _redact_details({"value": text})["value"] == text


@PROPERTY_SETTINGS
@given(valid_token, st.text(alphabet="abcXYZ -_=/", max_size=30))
def test_tokens_are_redacted_everywhere(token, wrapper):
    redacted = _redact_details(
        {"direct": f"{wrapper}{token}", "nested": [{"url": f"/bot{token}/"}]}
    )

    assert token not in str(redacted)
    assert "<redacted>" in redacted["direct"]
    assert redacted["nested"] == [{"url": "/bot<redacted>/"}]


@PROPERTY_SETTINGS
@given(st.text(min_size=1, max_size=40))
def test_permanent_markers_block_retry(message):
    error = RuntimeError(f"permission denied: {message}")

    assert _is_transient_db_error(error) is False


@PROPERTY_SETTINGS
@given(st.text(min_size=1, max_size=40))
def test_connection_messages_are_transient(message):
    error = RuntimeError(f"connection reset: {message}")

    assert _is_transient_db_error(error) is True


@PROPERTY_SETTINGS
@given(st.from_regex(r"4[2]\d{3}|23\d{3}", fullmatch=True))
def test_postgres_permanent_sqlstate_blocks_retry(sqlstate):
    assert _is_transient_db_error(RuntimeError(f"db error {sqlstate}")) is False


def test_duration_numbers_do_not_look_like_sqlstate():
    assert _is_transient_db_error(RuntimeError("timed out after 420ms")) is True
