"""Opt-in smoke tests against the real Postgres and Redis images.

Run with: RUN_CONTAINER_TESTS=1 .venv/bin/python -m pytest tests/integration/test_containers.py
"""

import os

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("RUN_CONTAINER_TESTS") != "1",
        reason="set RUN_CONTAINER_TESTS=1 to start Docker containers",
    ),
]


def test_postgres_image_accepts_queries():
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16-alpine") as postgres:
        result = postgres.exec(
            ["psql", "-U", "test", "-d", "test", "-tAc", "select 1"]
        )

    output = result.output.decode() if isinstance(result.output, bytes) else result.output

    assert result.exit_code == 0
    assert output.strip() == "1"


def test_redis_image_accepts_commands():
    from testcontainers.community.redis import RedisContainer

    with RedisContainer("redis:7-alpine") as redis_container:
        client = redis_container.get_client()

        assert client.set("container-smoke", "ok") is True
        assert client.get("container-smoke") == b"ok"
