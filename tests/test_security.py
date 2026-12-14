"""Plaintext token storage: no encryption machinery remains in config or code."""
import hashlib
import importlib.util

from app.core.config import Settings
from app.services.validation_queue_srv import token_hash


def test_settings_has_no_encryption_fields():
    for field in ("ENCRYPTION_KEY", "ENCRYPTION_KEY_LEGACY", "PSEUDONYMIZATION_KEY", "PLAINTEXT_TOKEN_MODE"):
        assert field not in Settings.model_fields


def test_security_module_removed():
    assert importlib.util.find_spec("app.core.security") is None


def test_token_hash_is_stable_sha256():
    token = "1234567890:AAtokenlike"
    assert token_hash(token) == hashlib.sha256(token.encode()).hexdigest()
