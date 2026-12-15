"""Bot listener entrypoint (`python -m app.services.bot_listener`).

Implementation lives in app/services/_bot_listener/ (runtime, commands,
login, updates, common) - import those modules directly.
"""
import asyncio
import contextlib

from app.services._bot_listener.runtime import main

if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main())
