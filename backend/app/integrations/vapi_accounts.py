"""Several saved Vapi accounts, exactly one active.

Each account is an integration_configs row (kind "vapi"): its own encrypted private key,
public key, webhook secret, selected assistant and options. The setting vapi_active_account
names the active one. What "active" decides:

* new website voice calls use the active account's public key and assistant;
* the dashboard's assistant, tool sync, verify and test actions act on the active account;
* the vapi_tools table holds the active account's tool ids. On a switch it is saved into the
  outgoing account (options.tool_state) and the incoming account's saved state is restored,
  so ids from one Vapi account are never used against another.

What a switch does NOT do: it does not change anything in Vapi, and it does not cut off calls
already in progress. The gateway accepts the webhook secret of every saved account and pins
each call to the account it first authenticated with (calls.vapi_account).

Switching, disconnecting and archiving are approval-gated: called without confirm they return a
preview (target, change, impact) and change nothing."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.vapi_manager import (
    ACTIVE_SETTING,
    NAME,
    IntegrationError,
    VapiManager,
    active_account,
)
from app.models import Call, IntegrationConfig, IntegrationRun, Setting, VapiTool

TOOL_FIELDS = (
    "vapi_tool_id",
    "definition_hash",
    "status",
    "attached",
    "verify_detail",
    "last_test_ok",
)


def _now() -> datetime:
    return datetime.now(UTC)


def _card(row: IntegrationConfig, active: str, open_calls: int) -> dict[str, Any]:
    o = row.options or {}
    return {
        "name": row.name,
        "label": row.label or row.name,
        "active": row.name == active,
        "status": row.status,
        "key_hint": row.key_hint,  # last characters only; the key itself never leaves the server
        "public_key_set": bool(o.get("public_key") or row.public_key_enc),
        "assistant": {"id": row.assistant_id, "name": row.assistant_name},
        "mode": o.get("mode"),
        "webhook_secret_set": bool(row.webhook_secret_enc),
        "connected_at": row.connected_at.isoformat() if row.connected_at else None,
        "last_checked_at": row.last_checked_at.isoformat() if row.last_checked_at else None,
        "last_error": row.last_error,
        "archived": row.archived_at is not None,
        "calls_in_progress": open_calls,
    }


async def _open_calls(db: AsyncSession, name: str) -> int:
    """Calls on this account that have not ended and were active in the last 2 hours."""
    since = _now() - timedelta(hours=2)
    q = (
        select(func.count())
        .select_from(Call)
        .where(Call.status != "ended", Call.started_at >= since)
    )
    if name == NAME:
        q = q.where((Call.vapi_account == name) | Call.vapi_account.is_(None))
    else:
        q = q.where(Call.vapi_account == name)
    return await db.scalar(q) or 0


async def list_accounts(db: AsyncSession, *, archived: bool = False) -> dict[str, Any]:
    active = await active_account(db)
    q = select(IntegrationConfig).where(IntegrationConfig.kind == "vapi")
    if not archived:
        q = q.where(IntegrationConfig.archived_at.is_(None))
    rows = list(await db.scalars(q.order_by(IntegrationConfig.name)))
    if not any(r.name == NAME for r in rows):
        rows.insert(
            0,
            IntegrationConfig(
                name=NAME, label="Primary Vapi account", options={}, status="not_connected"
            ),
        )
    return {
        "active": active,
        "accounts": [_card(r, active, await _open_calls(db, r.name)) for r in rows],
    }


async def add_account(
    db: AsyncSession, label: str, api_key: str, actor: str, *, transport: Any = None
) -> dict[str, Any]:
    """Save a new account and validate its key against Vapi (read-only: lists assistants).
    The new account is NOT made active."""
    label = label.strip()[:80]
    if not label:
        raise IntegrationError("Give the account a name")
    exists = await db.scalar(
        select(IntegrationConfig).where(
            func.lower(IntegrationConfig.label) == label.lower(),
            IntegrationConfig.archived_at.is_(None),
        )
    )
    if exists:
        raise IntegrationError("An account with that name is already saved")
    name = f"vapi-{secrets.token_hex(4)}"
    db.add(IntegrationConfig(name=name, kind="vapi", label=label, options={}, updated_by=actor))
    await db.flush()
    m = VapiManager(db, account=name, transport=transport)
    try:
        out = await m.connect(api_key, actor)
    except Exception:
        row = await db.get(IntegrationConfig, name)
        if row is not None:
            await db.delete(row)
            await db.commit()
        raise
    return out | {"account": name, "label": label, "active": False}


async def _get(db: AsyncSession, name: str) -> IntegrationConfig:
    row = await db.get(IntegrationConfig, name)
    if row is None or row.kind != "vapi":
        if name == NAME:
            row = IntegrationConfig(name=NAME, label="Primary Vapi account", options={})
            db.add(row)
            await db.flush()
            return row
        raise IntegrationError("Unknown Vapi account")
    return row


async def preview_switch(db: AsyncSession, target: str) -> dict[str, Any]:
    current = await active_account(db)
    row = await _get(db, target)
    if row.archived_at is not None:
        raise IntegrationError("That account is archived; restore it first")
    cur = await _get(db, current)
    m = VapiManager(db, account=target)
    key, _ = await m.api_key()
    problems = []
    if not key:
        problems.append("No private API key is saved for this account")
    if not (await m.config()).assistant_id:
        problems.append("No assistant is selected in this account yet")
    return {
        "requires_approval": True,
        "action": "switch_active_vapi_account",
        "target": {
            "name": row.name,
            "label": row.label or row.name,
            "assistant": row.assistant_name or row.assistant_id,
        },
        "change": f"Active Vapi account: {cur.label or cur.name} -> {row.label or row.name}",
        "impact": [
            "New website voice calls will use the target account's public key and assistant.",
            "Assistant, tool sync, verify and test actions in the dashboard will act on the "
            "target account.",
            f"{await _open_calls(db, current)} call(s) in progress on the current account keep "
            "working: its webhook secret stays accepted and each call stays on its own account.",
            "Nothing is changed in either Vapi account by the switch itself.",
            "Tool sync state is saved per account; switching back restores it.",
        ],
        "problems": problems,
        "already_active": target == current,
    }


async def switch(db: AsyncSession, target: str, actor: str) -> dict[str, Any]:
    preview = await preview_switch(db, target)
    if preview["already_active"]:
        return {"ok": True, "active": target, "note": "Already the active account"}
    if preview["problems"]:
        raise IntegrationError("; ".join(preview["problems"]))
    current = await active_account(db)
    cur, row = await _get(db, current), await _get(db, target)
    tools = list(await db.scalars(select(VapiTool)))
    cur.options = {
        **(cur.options or {}),
        "tool_state": {t.name: {f: getattr(t, f) for f in TOOL_FIELDS} for t in tools},
    }
    saved = (row.options or {}).get("tool_state") or {}
    for t in tools:
        state = saved.get(t.name)
        if state:
            for f in TOOL_FIELDS:
                setattr(t, f, state.get(f))
        else:
            t.vapi_tool_id = t.definition_hash = None
            t.status, t.attached, t.verify_detail, t.last_test_ok = "not_synced", False, [], None
        t.last_synced_at = t.last_verified_at = t.live_verified_at = None
    setting = await db.get(Setting, ACTIVE_SETTING)
    if setting is None:
        db.add(Setting(key=ACTIVE_SETTING, value=target))
    else:
        setting.value = target
    for name, action in ((current, "switched_away"), (target, "switched_to")):
        db.add(
            IntegrationRun(
                integration=name,
                action=action,
                actor=actor,
                ok=True,
                summary={"from": current, "to": target},
                finished_at=_now(),
            )
        )
    await db.commit()
    return {
        "ok": True,
        "active": target,
        "previous": current,
        "next": "Run Verify to read the target account's assistant and tools back from Vapi.",
    }


async def rename(db: AsyncSession, name: str, label: str, actor: str) -> dict[str, Any]:
    row = await _get(db, name)
    row.label, row.updated_by = label.strip()[:80] or row.label, actor
    await db.commit()
    return {"ok": True, "name": name, "label": row.label}


async def preview_archive(db: AsyncSession, name: str) -> dict[str, Any]:
    row = await _get(db, name)
    open_calls = await _open_calls(db, name)
    return {
        "requires_approval": True,
        "action": "disconnect_vapi_account",
        "target": {"name": name, "label": row.label or name},
        "change": "The saved private key, public key and webhook secret of this account are "
        "removed from ESTARA, and the account is archived.",
        "impact": [
            "Vapi itself is not changed: the assistant and its tools stay in the Vapi account.",
            "Tool calls signed with this account's webhook secret will be refused from now on"
            + (
                f", including {open_calls} call(s) that appear to be in progress."
                if open_calls
                else "."
            ),
        ],
        "blocked": name == await active_account(db),
        "blocked_reason": "Switch to another account before disconnecting the active one"
        if name == await active_account(db)
        else None,
    }


async def archive(db: AsyncSession, name: str, actor: str) -> dict[str, Any]:
    preview = await preview_archive(db, name)
    if preview["blocked"]:
        raise IntegrationError(preview["blocked_reason"])
    row = await _get(db, name)
    row.api_key_enc = row.key_hint = row.webhook_secret_enc = row.public_key_enc = None
    row.options = {k: v for k, v in (row.options or {}).items() if k != "public_key"}
    row.status, row.archived_at, row.updated_by = "not_connected", _now(), actor
    db.add(
        IntegrationRun(
            integration=name,
            action="disconnect",
            actor=actor,
            ok=True,
            summary={"archived": True},
            finished_at=_now(),
        )
    )
    await db.commit()
    return {"ok": True, "archived": name}


async def health(db: AsyncSession) -> list[dict[str, Any]]:
    """Per account: last check, last error, recent runs and failures (from integration_runs),
    and calls handled in the last 7 days."""
    out = []
    since = _now() - timedelta(days=7)
    for acc in (await list_accounts(db))["accounts"]:
        runs = list(
            await db.scalars(
                select(IntegrationRun)
                .where(IntegrationRun.integration == acc["name"])
                .order_by(IntegrationRun.started_at.desc())
                .limit(10)
            )
        )
        cq = select(func.count()).select_from(Call).where(Call.started_at >= since)
        cq = cq.where(
            (Call.vapi_account == acc["name"]) | (Call.vapi_account.is_(None))
            if acc["name"] == NAME
            else Call.vapi_account == acc["name"]
        )
        out.append(
            {
                "account": acc["name"],
                "label": acc["label"],
                "active": acc["active"],
                "status": acc["status"],
                "last_checked_at": acc["last_checked_at"],
                "last_error": acc["last_error"],
                "calls_7d": await db.scalar(cq) or 0,
                "recent_runs": [
                    {
                        "action": r.action,
                        "ok": r.ok,
                        "error": r.error,
                        "at": r.started_at.isoformat(),
                    }
                    for r in runs
                ],
                "recent_failures": sum(1 for r in runs if not r.ok),
            }
        )
    return out
