"""Fail when the public API contract changes without a snapshot update.

Regenerate after an intentional API change:

    .venv/bin/python -c "import tests.conftest, json; \\
        from app.api.main import app; \\
        open('tests/contract/openapi.json', 'w').write( \\
            json.dumps(app.openapi(), indent=2, sort_keys=True))"
"""

import json
from pathlib import Path

from app.api.main import app

SNAPSHOT = Path(__file__).with_name("openapi.json")


def test_openapi_schema_matches_snapshot():
    expected = json.loads(SNAPSHOT.read_text(encoding="utf-8"))

    assert app.openapi() == expected
