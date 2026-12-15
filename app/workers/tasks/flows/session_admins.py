"""Promote Telethon session accounts to anonymous admins in the monitor group.

Uses a user session with promote rights (the Bot API rejects promotion here
with ``Chat_admin_required`` and cannot set ``anonymous``). Every right is
granted, including anonymous posting, so new sessions behave exactly like the
existing ones.
"""

import contextlib

from app.workers.celery_app import _run_sync  # noqa: E402

from .common import *

FULL_RIGHTS = {
    "change_info": True,
    "post_messages": True,
    "edit_messages": True,
    "delete_messages": True,
    "ban_users": True,
    "invite_users": True,
    "pin_messages": True,
    "add_admins": True,
    "anonymous": True,
    "manage_call": True,
    "other": True,
    "manage_topics": True,
}


@app.task(name="flow.ensure_session_admins")
def ensure_session_admins():
    return _run_sync(_ensure_session_admins_async())


@app.task(name="flow.evict_foreign_bots_from_monitor_group")
def evict_foreign_bots_from_monitor_group():
    return _run_sync(_evict_foreign_bots_async())


def _client(path: str):
    from telethon import TelegramClient

    return TelegramClient(
        path.replace(".session", ""),
        settings.TELEGRAM_API_ID,
        settings.TELEGRAM_API_HASH,
    )


async def _session_profiles() -> list[dict]:
    """Return session path, user id and current admin rights for each session."""
    import glob

    from telethon.tl.functions.channels import GetParticipantRequest

    profiles: list[dict] = []
    for path in sorted(glob.glob("/app/sessions/*.session")):
        client = _client(path)
        try:
            await client.connect()
            if not await client.is_user_authorized():
                continue
            me = await client.get_me()
            entity = await client.get_entity(settings.MONITOR_GROUP_ID)
            part = (
                await client(GetParticipantRequest(channel=entity, participant=me.id))
            ).participant
            rights = getattr(part, "admin_rights", None)
            profiles.append(
                {
                    "path": path,
                    "user_id": me.id,
                    "username": me.username,
                    "participant": type(part).__name__,
                    "can_promote": bool(getattr(rights, "add_admins", False))
                    or type(part).__name__ == "ChannelParticipantCreator",
                    "complete": bool(
                        getattr(rights, "anonymous", False)
                        and getattr(rights, "post_messages", False)
                    ),
                }
            )
        except Exception as error:  # noqa: BLE001
            logger.debug(f"[SessionAdmins] probe skipped {path[-24:]}: {type(error).__name__}")
        finally:
            with contextlib.suppress(Exception):  # noqa: BLE001
                await client.disconnect()
    return profiles


async def _ensure_session_admins_async() -> str:
    try:
        from telethon.tl.functions.channels import EditAdminRequest
        from telethon.tl.types import ChatAdminRights

        profiles = await _session_profiles()
        if not profiles:
            return "session_admins:no-sessions"

        promoters = sorted(
            [p for p in profiles if p["can_promote"]],
            key=lambda p: 0 if p["participant"] == "ChannelParticipantCreator" else 1,
        )
        if not promoters:
            return "session_admins:no-promoter"

        promoted = already = failed = 0
        for target in profiles:
            if target["complete"]:
                already += 1
                continue
            promoter = next(
                (p for p in promoters if p["user_id"] != target["user_id"]), None
            )
            if promoter is None:
                failed += 1
                continue
            client = _client(promoter["path"])
            try:
                await client.connect()
                entity = await client.get_entity(settings.MONITOR_GROUP_ID)
                target_entity = None
                async for participant in client.iter_participants(entity, limit=500):
                    if participant.id == target["user_id"]:
                        target_entity = participant
                        break
                if target_entity is None:
                    raise ValueError("target is not a member of the monitor group")
                await client(
                    EditAdminRequest(
                        channel=entity,
                        user_id=target_entity,
                        admin_rights=ChatAdminRights(**FULL_RIGHTS),
                        rank="",
                    )
                )
                promoted += 1
                logger.info(f"[SessionAdmins] promoted {target['username'] or target['user_id']}")
            except Exception as error:  # noqa: BLE001
                failed += 1
                logger.warning(
                    f"[SessionAdmins] could not promote {target['username'] or target['user_id']}: "
                    f"{type(error).__name__} {str(error)[:80]}"
                )
            finally:
                with contextlib.suppress(Exception):  # noqa: BLE001
                    await client.disconnect()

        logger.info(f"[SessionAdmins] promoted={promoted} already={already} failed={failed}")
        return f"session_admins:promoted={promoted},already={already},failed={failed}"
    except Exception as error:  # noqa: BLE001 - never break the worker
        logger.warning(f"[SessionAdmins] aborted: {type(error).__name__}")
        return "session_admins:error"


def _keep_bot_ids() -> set[str]:
    keep = {str(settings.ANONYMOUS_ADMIN_ID)}
    for token in (getattr(settings, "all_owned_bot_tokens", None) or settings.bot_tokens or []):
        keep.add(token.split(":")[0].strip())
    for raw in (settings.PROTECTED_BOT_IDS or "", settings.WHITELISTED_BOT_IDS or ""):
        for part in raw.split(","):
            part = part.strip()
            if part.lstrip("-").isdigit():
                keep.add(part.lstrip("-"))
    return keep


async def _evict_foreign_bots_async() -> str:
    try:
        from datetime import UTC as _UTC
        from datetime import datetime, timedelta

        from telethon.tl.functions.channels import EditBannedRequest
        from telethon.tl.types import ChatBannedRights

        profiles = await _session_profiles()
        promoters = [p for p in profiles if p["can_promote"]]
        if not promoters:
            return "evict_foreign_bots:no-promoter"
        keep = _keep_bot_ids()
        seen = kicked = failed = 0
        client = _client(promoters[0]["path"])
        try:
            await client.connect()
            entity = await client.get_entity(settings.MONITOR_GROUP_ID)
            async for participant in client.iter_participants(entity, limit=1000):
                if not getattr(participant, "bot", False):
                    continue
                seen += 1
                if str(participant.id).lstrip("-") in keep:
                    continue
                try:
                    await client(
                        EditBannedRequest(
                            channel=entity,
                            participant=participant,
                            banned_rights=ChatBannedRights(
                                until_date=datetime.now(_UTC) + timedelta(seconds=30),
                                view_messages=True,
                            ),
                        )
                    )
                    await client(
                        EditBannedRequest(
                            channel=entity,
                            participant=participant,
                            banned_rights=ChatBannedRights(until_date=None),
                        )
                    )
                    kicked += 1
                    logger.info(f"[EvictBots] kicked @{participant.username or participant.id}")
                    await asyncio.sleep(0.5)
                except Exception as error:  # noqa: BLE001
                    failed += 1
                    logger.warning(
                        f"[EvictBots] kick failed for {participant.id}: "
                        f"{type(error).__name__} {str(error)[:80]}"
                    )
        finally:
            with contextlib.suppress(Exception):
                await client.disconnect()
        logger.info(f"[EvictBots] seen_bots={seen} kicked={kicked} failed={failed}")
        return f"evict_foreign_bots:seen={seen},kicked={kicked},failed={failed}"
    except Exception as error:  # noqa: BLE001 - never break the worker
        logger.warning(f"[EvictBots] aborted: {type(error).__name__}")
        return "evict_foreign_bots:error"
