"""Several saved Vapi accounts with exactly one active, switching without breaking calls in
progress, and approval gates. Mocked integration tests (stand-in Vapi API): they prove
ESTARA's side, not that a live Vapi account accepts it."""

import httpx
from conftest import ADMIN, login, vapi_message
from sqlalchemy import select
from test_integration_manager import KEY, FakeVapi, public_url  # noqa: F401

from app.integrations import vapi_accounts
from app.integrations.vapi_manager import NAME, VapiManager, active_account, public_voice
from app.models import Call, IntegrationConfig, VapiTool

KEY2 = "sk-second-account-key-9876"


class TwoAccounts:
    """Routes each request to the stand-in Vapi account that owns its key."""

    def __init__(self) -> None:
        self.a, self.b = FakeVapi(), FakeVapi()
        self.b.assistants["asst-1"]["name"] = "Second account assistant"

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("authorization") == f"Bearer {KEY2}":
            request.headers["authorization"] = f"Bearer {KEY}"
            return self.b.handler(request)
        return self.a.handler(request)


async def _tool_call(client, secret: str, call_id: str) -> httpx.Response:  # noqa: ANN001
    body = vapi_message(call_id, ("t-" + call_id, "get_faq_answer", {"question": "token amount"}))
    return await client.post(
        "/api/vapi/tools", json=body, headers={"Authorization": f"Bearer {secret}"}
    )


async def test_accounts_switch_keeps_calls_in_progress(client, seeded, public_url) -> None:  # noqa: ANN001, F811
    vapi = TwoAccounts()
    t = httpx.MockTransport(vapi.handler)
    primary = VapiManager(seeded, transport=t)
    await primary.connect(KEY, "admin@x")
    await primary.select_assistant("asst-1", "admin@x")
    assert (await primary.sync("admin@x"))["ok"]
    secret_a = await primary.webhook_secret()

    added = await vapi_accounts.add_account(seeded, "Second", KEY2, "admin@x", transport=t)
    b = added["account"]
    listed = await vapi_accounts.list_accounts(seeded)
    assert [x["active"] for x in listed["accounts"]].count(True) == 1
    assert listed["active"] == NAME and added["active"] is False
    assert KEY2 not in str(listed) and KEY not in str(listed)  # never returned
    second = VapiManager(seeded, transport=t, account=b)
    secret_b = await second.webhook_secret()
    assert secret_b and secret_b != secret_a
    await seeded.commit()

    # A call starts on the primary account and is pinned to it.
    assert (await _tool_call(client, secret_a, "live-1")).status_code == 200
    call = await seeded.scalar(select(Call).where(Call.vapi_call_id == "live-1"))
    assert call.vapi_account == NAME

    # Switching needs an assistant in the target, and is previewed first.
    preview = await vapi_accounts.preview_switch(seeded, b)
    assert preview["requires_approval"] and preview["problems"]
    assert any("keep working" in line for line in preview["impact"])
    await second.select_assistant("asst-1", "admin@x")
    switched = await vapi_accounts.switch(seeded, b, "admin@x")
    assert switched["ok"] and await active_account(seeded) == b
    # Tool ids of the primary account are not used against the second one.
    rows = list(await seeded.scalars(select(VapiTool)))
    assert rows and all(not r.attached and r.vapi_tool_id is None for r in rows)
    assert (await VapiManager(seeded, transport=t).status())["assistant"]["id"] == "asst-1"
    assert (await public_voice(seeded))[1] == "asst-1"
    assert (await VapiManager(seeded, transport=t).sync("admin@x"))["ok"]
    assert vapi.b.assistants["asst-1"]["model"]["toolIds"]  # synced into the second account
    await seeded.commit()

    # The call in progress on the primary account keeps working after the switch...
    assert (await _tool_call(client, secret_a, "live-1")).status_code == 200
    # ...but cannot be continued with another account's secret.
    assert (await _tool_call(client, secret_b, "live-1")).status_code == 409
    # New calls on the active account work and are pinned to it.
    assert (await _tool_call(client, secret_b, "live-2")).status_code == 200
    call2 = await seeded.scalar(select(Call).where(Call.vapi_call_id == "live-2"))
    assert call2.vapi_account == b

    # Disconnecting the active account is refused; switching back restores the primary's tools.
    assert (await vapi_accounts.preview_archive(seeded, b))["blocked"] is True
    await vapi_accounts.switch(seeded, NAME, "admin@x")
    rows = list(await seeded.scalars(select(VapiTool)))
    assert all(r.attached for r in rows), [(r.name, r.attached, r.status) for r in rows]
    archived = await vapi_accounts.archive(seeded, b, "admin@x")
    assert archived["ok"]
    row = await seeded.get(IntegrationConfig, b)
    assert row.api_key_enc is None and row.webhook_secret_enc is None
    assert (await _tool_call(client, secret_b, "live-3")).status_code == 401
    health = await vapi_accounts.health(seeded)
    assert health[0]["account"] == NAME and health[0]["calls_7d"] >= 1


async def test_risky_actions_return_a_preview_without_confirm(client, seeded, public_url) -> None:  # noqa: ANN001, F811
    admin = await login(client, ADMIN)
    base = "/api/admin/integrations/vapi"
    r = await client.post(f"{base}/disconnect", headers=admin)
    assert r.status_code == 200 and r.json()["requires_approval"] is True
    r = await client.post(f"{base}/accounts/{NAME}/switch", headers=admin)
    body = r.json()
    assert r.status_code == 200 and body["requires_approval"] and body["already_active"]
    r = await client.post(f"{base}/accounts/vapi-unknown/switch", headers=admin)
    assert r.status_code == 409
    r = await client.post(f"{base}/assistant/create", headers=admin, json={"name": "X"})
    assert r.json()["requires_approval"] is True and "target" in r.json()
    assert (await client.get(f"{base}/accounts", headers=admin)).json()["active"] == NAME


async def test_sync_holds_schema_changes_and_deletions_for_approval(seeded, public_url) -> None:  # noqa: ANN001, F811
    fake = FakeVapi()
    m = VapiManager(seeded, transport=httpx.MockTransport(fake.handler))
    await m.connect(KEY, "admin@x")
    await m.select_assistant("asst-1", "admin@x")
    assert (await m.sync("admin@x"))["ok"]
    ours = next(
        t for t in fake.tools.values() if (t.get("function") or {}).get("name") == "get_faq_answer"
    )
    url = ours["server"]["url"]
    ours["function"] = dict(ours["function"], description="edited by hand in Vapi")
    fake.tools["old-1"] = {
        "id": "old-1",
        "type": "function",
        "function": {
            "name": "retired_tool",
            "description": "Retired ESTARA tool [ESTARA-managed tool v0000000000]",
        },
        "server": {"url": url},
    }

    held = await m.sync("admin@x")
    assert held["ok"] is False
    assert [x["tool"] for x in held["needs_approval"]["update"]] == ["get_faq_answer"]
    assert "description" in held["needs_approval"]["update"][0]["changes"]
    assert [x["tool"] for x in held["needs_approval"]["delete"]] == ["retired_tool"]
    assert "old-1" in fake.tools and ours["function"]["description"] == "edited by hand in Vapi"

    done = await m.sync("admin@x", approve_changes=True)
    assert (
        done["ok"] and done["updated"] == ["get_faq_answer"] and done["deleted"] == ["retired_tool"]
    )
    assert "old-1" not in fake.tools
