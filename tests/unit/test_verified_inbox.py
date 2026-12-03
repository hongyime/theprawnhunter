"""
Unit tests for verified inbox redaction logic.

This module tests the pure-function webhook URL redaction that extracts
only the host from a webhook URL, stripping path and query parameters
that may contain sensitive tokens.

Spec: docs/specs/verified-inbox-v1.md
"""


def redact_webhook_host(url: str | None) -> str | None:
    """
    Extract host (optionally host:port) from a webhook URL, discarding the
    path/token, query string, and any ``user:pass@`` userinfo.

    Input:  "https://evil.com:8443/bot123:ABC/secret"
    Output: "evil.com:8443"

    Input:  "https://admin:hunter2@panel.example.net/bot123/x"
    Output: "panel.example.net"          # userinfo credentials stripped

    Input:  None
    Output: None

    The port is intentionally retained (host:port identifies the C2 endpoint
    without exposing any secret), but ``netloc`` is NOT used because it would
    carry embedded ``user:pass@`` credentials into the output. We take the
    parsed ``hostname`` (which drops userinfo and port) and re-attach the port
    only when one is present.

    This is a pure function with no network calls or side effects.
    """
    if not url:
        return None
    try:
        from urllib.parse import urlsplit

        parsed = urlsplit(url)
        # Reject non-http(s) input (e.g. a bare token mistakenly stored) so it
        # can never leak through.
        if parsed.scheme.lower() not in {"http", "https"}:
            return None
        host = (parsed.hostname or "").lower().strip(".")
        if not host:
            return None
        if parsed.port:
            return f"{host}:{parsed.port}"
        return host
    except (ValueError, TypeError):
        return None


class TestRedactWebhookHost:
    """Pure function tests for webhook URL redaction."""

    def test_redact_extracts_host_from_full_url(self):
        """Full URL with path returns host only."""
        result = redact_webhook_host("https://evil.com:8443/bot123:ABC/secret")
        assert result == "evil.com:8443"

    def test_redact_preserves_port(self):
        """URL with port keeps port in output."""
        result = redact_webhook_host("https://api.example.com:8443/webhook")
        assert result == "api.example.com:8443"

    def test_redact_strips_query_string(self):
        """Query parameters are stripped."""
        result = redact_webhook_host("https://example.com/webhook?token=secret")
        assert result == "example.com"

    def test_redact_handles_http(self):
        """HTTP (non-HTTPS) URLs are handled."""
        result = redact_webhook_host("http://insecure.local/bot/path")
        assert result == "insecure.local"

    def test_redact_returns_none_for_none(self):
        """None input returns None."""
        assert redact_webhook_host(None) is None

    def test_redact_returns_none_for_empty(self):
        """Empty string returns None."""
        assert redact_webhook_host("") is None

    def test_redact_returns_none_for_whitespace(self):
        """Whitespace-only string returns None."""
        assert redact_webhook_host("   ") is None

    def test_redact_returns_none_for_invalid_url(self):
        """Invalid URL returns None gracefully."""
        assert redact_webhook_host("not-a-url") is None

    def test_redact_handles_url_without_path(self):
        """URL with no path still returns host."""
        result = redact_webhook_host("https://bots.example.com")
        assert result == "bots.example.com"

    def test_redact_handles_localhost(self):
        """Localhost URLs are handled."""
        result = redact_webhook_host("http://localhost:8080/hook")
        assert result == "localhost:8080"

    def test_redact_handles_ip_address(self):
        """IP address URLs are handled."""
        result = redact_webhook_host("https://192.168.1.100:443/bot")
        assert result == "192.168.1.100:443"

    def test_redact_does_not_expose_token_in_path(self):
        """Token-like strings in path are never in output."""
        # This URL has a bot token pattern in the path
        result = redact_webhook_host("https://evil.com/bot123456:ABC-DEF1234ghIkl-zyx57W2v1uTew")
        assert "bot123456" not in result
        assert "ABC-DEF" not in result
        assert result == "evil.com"

    def test_redact_strips_userinfo_credentials(self):
        """Embedded user:pass@ credentials must never appear in the output.

        Regression for the netloc-based implementation, which leaked userinfo
        (see docs/specs/verified-inbox-v1.md §6).
        """
        result = redact_webhook_host("https://admin:hunter2@panel.example.net/bot123:ABC/x")
        assert result == "panel.example.net"
        assert "admin" not in result
        assert "hunter2" not in result
        assert "@" not in result

    def test_redact_strips_userinfo_but_keeps_port(self):
        """Userinfo is dropped while a real port is preserved."""
        result = redact_webhook_host("https://user:pw@c2.evil.example:8443/hook")
        assert result == "c2.evil.example:8443"
        assert "user" not in result
        assert "pw" not in result

    def test_redact_rejects_non_http_scheme(self):
        """A mis-stored bare token or tg:// link never leaks through."""
        assert redact_webhook_host("tg://resolve?domain=x") is None
        assert redact_webhook_host("7654321:AAHsecretTOKENvalue") is None
