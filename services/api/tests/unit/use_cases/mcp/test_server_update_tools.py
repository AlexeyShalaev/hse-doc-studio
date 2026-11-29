"""admin_update_status, admin_update_check, admin_update_start: те же проверки и аудит, что у кнопок «Обновления»."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from hse_doc_studio.core.access.context import set_current_actor
from hse_doc_studio.core.access.entities import Actor, ActorSource
from hse_doc_studio.core.agent.tools import ToolDefinition
from hse_doc_studio.core.identity.errors import IdentityError
from hse_doc_studio.core.mcp.entities import McpCallOutcome, McpCallQuery, McpSettings, McpToolGroup
from hse_doc_studio.core.mcp.errors import McpErrorCode
from hse_doc_studio.core.server_update.entities import ReleaseInfo, RunStatus, UpdatePolicy
from hse_doc_studio.infra.mcp.local import MemoryMcpCallJournal
from hse_doc_studio.use_cases.mcp.call_tool import CallMcpToolUC, McpCallResult
from hse_doc_studio.use_cases.mcp.catalog import RULES_BY_NAME, McpToolEntry
from hse_doc_studio.use_cases.mcp.tools.server_update import (
    AdminUpdateCheckTool,
    AdminUpdateStartTool,
    AdminUpdateStatusTool,
)
from hse_doc_studio.use_cases.server_update.admin import UpdateAdmin
from hse_doc_studio.use_cases.server_update.service import EventReport, PollReport

from tests.unit.use_cases.server_update.test_update_service import (
    REL,
    Env,
    configure,
    make,
    updater_alive,
)
from tests.unit.use_cases.server_update.test_update_service import _destination as add_destination

pytestmark = pytest.mark.unit

_TOOLS = (AdminUpdateStatusTool, AdminUpdateCheckTool, AdminUpdateStartTool)
_START = "admin_update_start"
_ON = McpSettings(enabled=True, disabled_groups=frozenset(), enabled_dangerous=frozenset({_START}))


def _pat(*scopes: str, admin: bool = True) -> Actor:
    return Actor.user("boss", is_instance_admin=admin, source=ActorSource.pat, scopes=frozenset(scopes))


_ADMIN = _pat("mcp", "mcp:admin")


class _Deps:
    def __init__(self, env: Env) -> None:
        self._admin = UpdateAdmin(env.service)

    async def get(self, dependency_type: Any, component: str | None = None) -> Any:
        assert dependency_type is UpdateAdmin
        return self._admin


class _Catalog:
    def __init__(self, deps: _Deps) -> None:
        self._entries = {}
        for cls in _TOOLS:
            tool = cls(deps)  # type: ignore[arg-type]
            definition: ToolDefinition = tool.definition()
            name = definition.spec.name
            self._entries[name] = McpToolEntry(rule=RULES_BY_NAME[name], definition=definition)

    def get(self, name: str) -> McpToolEntry | None:
        return self._entries.get(name)


class _Settings:
    def __init__(self, value: McpSettings) -> None:
        self.value = value

    async def get(self) -> McpSettings:
        return self.value

    async def save(self, settings: McpSettings) -> None:
        self.value = settings


class _Stand:
    def __init__(self, env: Env, settings: McpSettings = _ON) -> None:
        self.env = env
        self.journal = MemoryMcpCallJournal()
        self.uc = CallMcpToolUC(
            _Catalog(_Deps(env)),  # type: ignore[arg-type]
            _Settings(settings),
            self.journal,
            None,  # type: ignore[arg-type]
            None,  # type: ignore[arg-type]
        )

    async def call(self, name: str, args: dict[str, object] | None = None) -> McpCallResult:
        return await self.uc.execute(name, args or {})

    async def ok(self, name: str, args: dict[str, object] | None = None) -> dict[str, Any]:
        out = await self.call(name, args)
        assert out.error_code is None, out.result.text
        return json.loads(out.result.text)

    async def nothing_started(self) -> None:
        assert self.env.runs.items == {}
        assert "update.run_request" not in [e.action for e in await self.env.audit.list()]


async def _stand(*, kind: str = "compose", settings: McpSettings = _ON, online: bool = True, **kw: Any) -> _Stand:
    env = make(releases=REL, kind=kind, **kw)
    await configure(env, policy=UpdatePolicy.notify)
    await env.service.check_now("setup")
    if online:
        await updater_alive(env)
    return _Stand(env, settings)


@pytest.fixture(autouse=True)
def _admin() -> Iterator[None]:
    set_current_actor(_ADMIN)
    yield
    set_current_actor(None)


def test__catalog__update_tools_are_admin_only_and_only_the_start_is_dangerous() -> None:
    rules = {cls.spec.name: RULES_BY_NAME[cls.spec.name] for cls in _TOOLS}

    assert all(r.meta.admin and r.meta.server_only and r.meta.group is McpToolGroup.admin for r in rules.values())
    assert {name for name, r in rules.items() if r.meta.dangerous} == {_START}
    assert {name for name, r in rules.items() if r.meta.read_only} == {"admin_update_status"}
    assert not McpSettings(enabled=True, disabled_groups=frozenset()).allows(rules[_START].meta)
    assert not McpSettings(enabled=True, enabled_dangerous=frozenset({_START})).allows(rules[_START].meta)
    # Отката через MCP нет.
    assert not [n for n in RULES_BY_NAME if "rollback" in n or "downgrade" in n]


@pytest.mark.parametrize(
    ("actor", "settings", "code"),
    [
        (_pat("mcp", "mcp:admin", admin=False), _ON, McpErrorCode.tool_disabled),
        (_pat("mcp"), _ON, McpErrorCode.tool_disabled),
        (_ADMIN, McpSettings(enabled=True, disabled_groups=frozenset()), McpErrorCode.tool_disabled),
        (_ADMIN, McpSettings(enabled=True, enabled_dangerous=frozenset({_START})), McpErrorCode.tool_disabled),
        (_ADMIN, McpSettings(), McpErrorCode.mcp_disabled),
    ],
    ids=["not-an-admin", "token-without-mcp-admin", "tool-not-enabled", "admin-group-off", "mcp-off"],
)
async def test__start__refused_before_the_use_case(actor: Actor, settings: McpSettings, code: McpErrorCode) -> None:
    stand = await _stand(settings=settings)
    set_current_actor(actor)

    out = await stand.call(_START, {"version": "0.3.2", "confirm": True, "accept_risk": True})

    assert out.error_code is code
    await stand.nothing_started()
    assert (await stand.journal.recent(McpCallQuery()))[0].outcome is McpCallOutcome.denied


@pytest.mark.parametrize("name", ["admin_update_status", "admin_update_check"])
async def test__status_and_check__non_admin_is_refused(name: str) -> None:
    stand = await _stand()
    set_current_actor(_pat("mcp", "mcp:admin", admin=False))

    assert (await stand.call(name)).error_code is McpErrorCode.tool_disabled


async def test__handlers__check_the_admin_role_themselves() -> None:
    """Даже мимо отбора каталога сценарий требует админа установки на каждый вызов."""
    stand = await _stand()
    set_current_actor(_pat("mcp", "mcp:admin", admin=False))
    deps = _Deps(stand.env)

    for cls, args in (
        (AdminUpdateStatusTool, {}),
        (AdminUpdateCheckTool, {}),
        (AdminUpdateStartTool, {"version": "0.3.2"}),
        (AdminUpdateStartTool, {"version": "0.3.2", "confirm": True}),
    ):
        with pytest.raises(IdentityError):
            await cls(deps).handle(None, args)  # type: ignore[arg-type]
    await stand.nothing_started()


async def test__start__without_confirm__only_describes() -> None:
    stand = await _stand()

    body = await stand.ok(_START, {"version": "0.3.2"})

    assert (body["confirm_required"], body["from_version"], body["to_version"]) == (True, "0.3.1", "0.3.2")
    assert (body["database_snapshot_by_updater"], body["risk_acceptance_required"]) == (True, False)
    await stand.nothing_started()


async def test__start__confirmed__queues_the_button_run_and_audits_that_it_came_through_mcp() -> None:
    stand = await _stand()

    body = await stand.ok(_START, {"version": "0.3.2", "confirm": True})

    run = await stand.env.runs.active()
    assert run is not None
    assert (body["started"], body["run_id"], body["status"]) == (True, run.id, "queued")
    assert (run.to_version, run.trigger.value, run.requested_by) == ("0.3.2", "manual", "boss")
    (event,) = [e for e in await stand.env.audit.list() if e.action == "update.run_request"]
    assert (event.actor_id, event.target, event.details["via"]) == ("boss", run.id, "mcp")


async def test__button__audit_has_no_mcp_mark() -> None:
    stand = await _stand()

    await UpdateAdmin(stand.env.service).start(_ADMIN, "0.3.2")

    (event,) = [e for e in await stand.env.audit.list() if e.action == "update.run_request"]
    assert "via" not in event.details


async def test__start__kubernetes_without_backup__needs_the_risk_accepted() -> None:
    stand = await _stand(kind="kubernetes")
    args: dict[str, object] = {"version": "0.3.2", "confirm": True}

    preview = await stand.ok(_START, {"version": "0.3.2"})
    refused = await stand.call(_START, args)

    assert preview["risk_acceptance_required"] is True
    assert "accept_risk: true" in preview["hint"]
    assert {"no_database_snapshot", "no_full_backup", "risk_acceptance_required"} <= {
        w["code"] for w in preview["warnings"]
    }
    assert refused.error_code is McpErrorCode.invalid_arguments
    assert refused.result.text.startswith("risk_not_confirmed")
    await stand.nothing_started()

    await stand.ok(_START, {**args, "accept_risk": True})

    (event,) = [e for e in await stand.env.audit.list() if e.action == "update.run_request"]
    assert (event.details["risk_accepted"], event.details["via"]) == (True, "mcp")


async def test__start__kubernetes_with_a_destination__full_backup_first_and_no_risk_question() -> None:
    stand = await _stand(kind="kubernetes")
    await configure(stand.env, policy=UpdatePolicy.notify, backup_first=True)
    await add_destination(stand.env)

    preview = await stand.ok(_START, {"version": "0.3.2"})
    body = await stand.ok(_START, {"version": "0.3.2", "confirm": True})

    assert (preview["full_backup_before_update"], preview["risk_acceptance_required"]) == (True, False)
    assert body["status"] == "waiting_backup"
    assert stand.env.backup.started == 1


async def test__start__already_running__refused_both_in_preview_and_confirmed() -> None:
    stand = await _stand()
    await stand.ok(_START, {"version": "0.3.2", "confirm": True})

    for confirm in (False, True):
        out = await stand.call(_START, {"version": "0.3.2", "confirm": confirm})
        assert out.error_code is McpErrorCode.failed
        assert out.result.text.startswith("already_running")
    assert len(stand.env.runs.items) == 1


@pytest.mark.parametrize(
    ("kw", "args", "expected"),
    [
        ({"executor": False}, {"version": "0.3.2"}, "executor_unavailable"),
        ({"online": False}, {"version": "0.3.2"}, "updater_offline"),
        ({}, {"version": "9.9.9"}, "unknown_version"),
        ({}, {"version": "0.3.1"}, "nothing_to_update"),
        ({}, {}, "version"),
        ({}, {"version": "  "}, "version"),
    ],
)
async def test__start__refusals_of_the_button(kw: dict[str, Any], args: dict[str, object], expected: str) -> None:
    stand = await _stand(**kw)

    out = await stand.call(_START, {**args, "confirm": True})

    assert out.error_code is not None
    assert expected in out.result.text
    await stand.nothing_started()


async def test__status__says_what_is_available_and_why_nothing_can_run() -> None:
    offline = await (await _stand(online=False)).ok("admin_update_status")
    manual = await (await _stand(executor=False)).ok("admin_update_status")
    ready = await (await _stand(kind="kubernetes")).ok("admin_update_status")

    assert [b["code"] for b in offline["blockers"]] == ["updater_offline"]
    assert (manual["executor"], [b["code"] for b in manual["blockers"]]) == ("none", ["executor_unavailable"])
    assert (ready["current_version"], ready["available"]["version"], ready["newer_versions"]) == (
        "0.3.1",
        "0.3.2",
        ["0.3.2"],
    )
    assert (ready["can_update"], ready["blockers"], ready["risk_acceptance_required"]) == (True, [], True)
    assert ready["backup_destination_configured"] is False


async def test__status__shows_progress_log_and_redacted_errors_of_a_run() -> None:
    stand = await _stand()
    run_id = (await stand.ok(_START, {"version": "0.3.2", "confirm": True}))["run_id"]
    await stand.env.service.poll(PollReport(updater_version="0.3.1"))
    secret = "cannot read /var/run/secrets/token with token=abc123 at 10.1.2.3:443"
    now = stand.env.clock()
    await stand.env.service.report(run_id, EventReport(1, now, "migrate", "info", "applying", from_revision="r1"))

    running = await stand.ok("admin_update_status")
    await stand.env.service.report(
        run_id,
        EventReport(
            2, now, "health", "error", secret, status=RunStatus.failed, to_revision="r2", error_code="health_failed"
        ),
    )
    done = await stand.ok("admin_update_status", {"run_id": run_id})

    assert (running["active_run"]["status"], running["active_run"]["phase"]) == ("running", "migrate")
    assert [b["code"] for b in running["blockers"]] == ["already_running"]
    assert (done["active_run"], done["run"]["finished"], done["run"]["status"]) == (None, True, "failed")
    assert (done["run"]["error_code"], done["run"]["schema_changed"]) == ("health_failed", True)
    assert [e["phase"] for e in done["run"]["events"]][-2:] == ["migrate", "health"]
    dumped = json.dumps(done)
    assert "abc123" not in dumped
    assert "10.1.2.3" not in dumped
    assert "/var/run" not in dumped


async def test__status__unknown_run__not_found() -> None:
    stand = await _stand()

    out = await stand.call("admin_update_status", {"run_id": "nope"})

    assert out.error_code is McpErrorCode.invalid_arguments
    assert out.result.text.startswith("not_found")


async def test__check__fetches_a_fresh_release_and_audits_through_mcp() -> None:
    stand = await _stand()
    stand.env.source.answer = type(stand.env.source.answer)(releases=(ReleaseInfo("0.4.0"), *REL), checked=True)

    stale = await stand.call(_START, {"version": "0.4.0"})
    body = await stand.ok("admin_update_check")

    assert stale.result.text.startswith("unknown_version")
    assert body["available"]["version"] == "0.4.0"
    event = (await stand.env.audit.list(action="update.check"))[0]
    assert (event.actor_id, event.details) == ("boss", {"via": "mcp"})
