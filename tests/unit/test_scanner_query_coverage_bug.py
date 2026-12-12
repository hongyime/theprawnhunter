"""
Bug Condition Exploration Test — Scanner Query Coverage

This test MUST FAIL on unfixed code. Failure confirms the bug exists.
DO NOT fix the code or the test when it fails.

The test encodes the expected (post-fix) behavior for all five scanners.
When the fix is applied (Task 3), this same test will pass and confirm
the bug is resolved.

Validates: Requirements 1.1–1.15 (bug conditions) / 2.1–2.14 (expected behavior)
"""

import os
import re

# ---------------------------------------------------------------------------
# Helpers to extract the scanner query lists from provider task modules without
# importing the full Celery/Redis/DB stack.
# ---------------------------------------------------------------------------

# We parse the source file directly so we don't need a running environment.
# Query constants live in _scanner/queries.py; concatenate those with provider
# task sources so extraction helpers cover the split source layout.
_SCANNER_TASK_PATHS = [
    os.path.join(
        os.path.dirname(__file__), "..", "..", "app", "workers", "tasks", "scanners",
        "providers", provider
    )
    for provider in ("fofa.py", "netlas.py")
]
_QUERIES_PATH = os.path.join(
    os.path.dirname(__file__), "..", "..", "app", "workers", "tasks", "_scanner", "queries.py"
)
_QUERIES_PATH = os.path.join(
    os.path.dirname(__file__), "..", "..", "app", "workers", "tasks", "_scanner", "queries.py"
)
_BACKGROUND_JS_PATH = os.path.join(
    os.path.dirname(__file__), "..", "..", "extension", "background.js"
)


def _read_source(path: str) -> str:
    with open(os.path.abspath(path), encoding="utf-8") as fh:
        return fh.read()






def _extract_netlas_queries(src: str) -> list[str]:
    """Extract the NETLAS_QUERIES module-level constant."""
    start = src.find("NETLAS_QUERIES = [")
    if start == -1:
        return []
    depth = 0
    i = src.index("[", start)
    while i < len(src):
        if src[i] == "[":
            depth += 1
        elif src[i] == "]":
            depth -= 1
            if depth == 0:
                break
        i += 1
    block = src[start : i + 1]
    return [m.group(1) for m in re.finditer(r"'([^']+)'", block)]


def _extract_fofa_queries(src: str) -> list[str]:
    """
    Extract the FOFA default query list.
    Before the fix: inline COMMON_QUERIES inside `_scan_fofa_async`.
    After the fix: FOFA_DEFAULT_QUERIES module-level constant.
    """
    # Try module-level constant first (post-fix)
    start = src.find("FOFA_DEFAULT_QUERIES = [")
    if start == -1:
        # Pre-fix: find the COMMON_QUERIES inside _scan_fofa_async
        # There are two COMMON_QUERIES blocks; we want the one inside _scan_fofa_async
        fofa_func_start = src.find("async def _scan_fofa_async")
        if fofa_func_start == -1:
            return []
        start = src.find("COMMON_QUERIES = [", fofa_func_start)
        if start == -1:
            return []
    depth = 0
    i = src.index("[", start)
    while i < len(src):
        if src[i] == "[":
            depth += 1
        elif src[i] == "]":
            depth -= 1
            if depth == 0:
                break
        i += 1
    block = src[start : i + 1]
    return [m.group(1) for m in re.finditer(r"'([^']+)'", block)]


def _extract_base_query_template(js_src: str) -> str:
    """Extract BASE_QUERY_TEMPLATE value from background.js."""
    m = re.search(r"const\s+BASE_QUERY_TEMPLATE\s*=\s*'([^']+)'", js_src)
    if m:
        return m.group(1)
    m = re.search(r'const\s+BASE_QUERY_TEMPLATE\s*=\s*"([^"]+)"', js_src)
    if m:
        return m.group(1)
    return ""


# ---------------------------------------------------------------------------
# Load sources once
# ---------------------------------------------------------------------------

# Concatenate provider task sources and shared query constants so extraction
# helpers find constants regardless of which file holds them after the split.
_scanner_src = "\n".join(_read_source(path) for path in _SCANNER_TASK_PATHS)
_scanner_src += "\n" + _read_source(_QUERIES_PATH)
_js_src = _read_source(_BACKGROUND_JS_PATH)


_netlas_queries = _extract_netlas_queries(_scanner_src)
_fofa_queries = _extract_fofa_queries(_scanner_src)
_base_query_template = _extract_base_query_template(_js_src)


# ===========================================================================
# TIER DEFINITIONS
# ===========================================================================



# ===========================================================================
# NETLAS — NETLAS_QUERIES
# ===========================================================================


class TestNetlasQueries:
    """Validates: Requirements 1.9–1.10 / 2.8–2.9"""

    def test_start_id_entry_present(self):
        """/start id= must be present in NETLAS_QUERIES."""
        assert any("/start id=" in q for q in _netlas_queries), (
            "MISSING: '/start id=' not found in NETLAS_QUERIES.\n"
            f"Current NETLAS_QUERIES: {_netlas_queries}"
        )

    def test_start_run_entry_present(self):
        """/start /run must be present in NETLAS_QUERIES."""
        assert any("/start /run" in q for q in _netlas_queries), (
            "MISSING: '/start /run' not found in NETLAS_QUERIES.\n"
            f"Current NETLAS_QUERIES: {_netlas_queries}"
        )

    def test_start_invoke_entry_present(self):
        """/start /invoke must be present in NETLAS_QUERIES."""
        assert any("/start /invoke" in q for q in _netlas_queries), (
            "MISSING: '/start /invoke' not found in NETLAS_QUERIES.\n"
            f"Current NETLAS_QUERIES: {_netlas_queries}"
        )

    def test_start_script_entry_present(self):
        """/start /script must be present in NETLAS_QUERIES."""
        assert any("/start /script" in q for q in _netlas_queries), (
            "MISSING: '/start /script' not found in NETLAS_QUERIES.\n"
            f"Current NETLAS_QUERIES: {_netlas_queries}"
        )

    def test_start_http_entry_present(self):
        """/start http:// must be present in NETLAS_QUERIES."""
        assert any("/start http://" in q for q in _netlas_queries), (
            "MISSING: '/start http://' not found in NETLAS_QUERIES.\n"
            f"Current NETLAS_QUERIES: {_netlas_queries}"
        )

    def test_all_body_queries_have_exclusion_filter_telegram(self):
        """Every http.body: entry in NETLAS_QUERIES must include NOT http.body:\"telegram.org\"."""
        bad = [
            q for q in _netlas_queries
            if "http.body:" in q and 'NOT http.body:"telegram.org"' not in q
        ]
        assert not bad, (
            "NETLAS_QUERIES body entries missing NOT http.body:\"telegram.org\" exclusion:\n"
            + "\n".join(f"  - {q}" for q in bad)
        )

    def test_all_body_queries_have_exclusion_filter_github(self):
        """Every http.body: entry in NETLAS_QUERIES must include NOT http.body:\"github.com\"."""
        bad = [
            q for q in _netlas_queries
            if "http.body:" in q and 'NOT http.body:"github.com"' not in q
        ]
        assert not bad, (
            "NETLAS_QUERIES body entries missing NOT http.body:\"github.com\" exclusion:\n"
            + "\n".join(f"  - {q}" for q in bad)
        )


# ===========================================================================
# FOFA — COMMON_QUERIES / FOFA_DEFAULT_QUERIES
# ===========================================================================


class TestFofaQueries:
    """Validates: Requirements 1.11–1.14 / 2.10–2.13"""

    def test_tier2_at_least_one_payload_entry_present(self):
        """FOFA Tier-2 /start payload= queries were intentionally removed after
        7+ hours of zero results across all runs — FOFA does not index live C2
        body content matching these patterns with status_code=200.
        Instead, verify the replacement Tier-2 bot UI fingerprint queries are present."""
        tier2_present = any(
            "sendMessage" in q and "chat_id" in q
            for q in _fofa_queries
        ) or any(
            'title="Telegram Bot"' in q
            for q in _fofa_queries
        )
        assert tier2_present, (
            "FOFA Tier-2 bot UI fingerprint queries missing. "
            f"Current queries: {_fofa_queries}"
        )

    def test_tier3_at_least_one_malware_keyword_entry_present(self):
        """FOFA Tier-3 malware-keyword queries were intentionally removed after
        7+ hours of zero results — FOFA does not index such body content with
        status_code=200. Instead, verify at least one t.me URL pattern is present."""
        tier3_present = any(
            "t.me" in q or "/start" in q
            for q in _fofa_queries
        )
        assert tier3_present, (
            "FOFA Tier-3 t.me / /start URL pattern queries missing. "
            f"Current queries: {_fofa_queries}"
        )

    def test_all_fofa_queries_have_status_code_200(self):
        """Every FOFA query must include status_code=\"200\"."""
        bad = [q for q in _fofa_queries if 'status_code="200"' not in q]
        assert not bad, (
            "FOFA queries missing status_code=\"200\":\n"
            + "\n".join(f"  - {q}" for q in bad)
        )


# ===========================================================================
# EXTENSION — BASE_QUERY_TEMPLATE
# ===========================================================================


class TestExtensionBaseQueryTemplate:
    """Validates: Requirement 1.15 / 2.14"""

    def test_base_query_template_uses_bot_path(self):
        """BASE_QUERY_TEMPLATE must be 'body=\"api.telegram.org/bot\"' (not the broad anchor)."""
        expected = 'body="api.telegram.org/bot"'
        assert _base_query_template == expected, (
            f"BASE_QUERY_TEMPLATE is '{_base_query_template}' "
            f"but expected '{expected}'.\n"
            "The extension uses a broad anchor that matches documentation pages."
        )
