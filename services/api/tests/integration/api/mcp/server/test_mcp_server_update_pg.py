"""Обновление сервера через `/mcp` на настоящем приложении и Postgres: три согласия, отказы, аудит и ход запуска."""

from __future__ import annotations

import json
from typing import Any

import pytest
from hse_doc_studio.api.config import settings
from hse_doc_studio.core.server_update.entities import ReleaseInfo
from hse_doc_studio.core.server_update.protocols import FeedAnswer
from hse_doc_studio.infra.update.release_source import FeedReleaseSource
from pydantic import SecretStr

from tests.integration.api.mcp.server.test_mcp_server_pg import _call, _enable, _rpc, _token
from tests.integration.api.personal.conftest import Stand

pytestmark = pytest.mark.pg

_ADMIN = "stand-admin@example.org"
_START = "admin_update_start"
_UPDATER = "updater-test-token"
_NEXT = "999.0.0"


@pytest.fixture
def executor(monkeypatch: pytest.MonkeyPatch) -> None:
    """Исполнитель kubernetes включён, а список релизов не ходит в сеть. Просить раньше `stand`."""

    async def fetch(_: FeedReleaseSource) -> FeedAnswer:
        return FeedAnswer(releases=(ReleaseInfo(_NEXT, digests_url="https://example.org/d.json"),), checked=True)

    monkeypatch.setattr(FeedReleaseSource, "fetch", fetch)
    monkeypatch.setattr(settings.server_update, "enabled", True)
    monkeypatch.setattr(settings.server_update, "executor", "kubernetes")
    monkeypatch.setattr(settings.server_update, "updater_token", SecretStr(_UPDATER))


def _updater(stand: Stand, path: str, body: dict[str, Any]) -> dict[str, Any]:
    resp = stand.client.post(f"/api/updater/v1{path}", json=body, headers={"Authorization": f"Bearer {_UPDATER}"})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _body(result: dict[str, Any]) -> dict[str, Any]:
    assert result["isError"] is False, result
    return json.loads(result["content"][0]["text"])


async def test__update__admin_agent_starts_the_update_and_follows_it(executor: None, stand: Stand) -> None:
    _enable(stand, disabled_groups=[], enabled_dangerous=[_START])
    headers = _token(stand, _ADMIN, ["mcp", "mcp:admin"])
    _updater(stand, "/poll", {"protocol": 1, "updater_version": "0.1.0", "busy": True})
    start = {"version": _NEXT, "confirm": True}

    checked = _body(_call(stand, headers, "admin_update_check", {}))
    preview = _body(_call(stand, headers, _START, {"version": _NEXT}))
    unaccepted = _call(stand, headers, _START, start)

    assert (checked["available"]["version"], checked["executor"], checked["can_update"]) == (_NEXT, "kubernetes", True)
    assert (preview["confirm_required"], preview["risk_acceptance_required"]) == (True, True)
    assert unaccepted["isError"] is True
    assert unaccepted["content"][0]["text"].startswith("risk_not_confirmed")

    started = _body(_call(stand, headers, _START, {**start, "accept_risk": True}))
    again = _call(stand, headers, _START, {**start, "accept_risk": True})

    assert again["content"][0]["text"].startswith("already_running")
    run_id = started["run_id"]
    assert _updater(stand, "/poll", {"protocol": 1, "updater_version": "0.1.0"})["run"]["run_id"] == run_id
    _updater(
        stand,
        f"/runs/{run_id}/events",
        {"seq": 1, "at": "2026-11-29T10:00:00+00:00", "phase": "migrate", "level": "info", "message": "applying"},
    )
    status = _body(_call(stand, headers, "admin_update_status", {"run_id": run_id}))

    assert (status["run"]["status"], status["run"]["phase"], status["run"]["finished"]) == ("running", "migrate", False)
    assert status["run"]["requested_by_name"]
    assert status["run"]["events"][-1]["message"] == "applying"
    assert [b["code"] for b in status["blockers"]] == ["already_running"]
    audit = stand.admin().get("/api/admin/audit", params={"action": "update.run_request"}).json()["items"]
    (event,) = audit
    assert (event["target"], event["details"]["via"], event["details"]["risk_accepted"]) == (run_id, "mcp", True)
    (check,) = stand.admin().get("/api/admin/audit", params={"action": "update.check"}).json()["items"]
    assert check["details"] == {"via": "mcp"}


async def test__update__start_is_off_until_enabled_by_name_and_needs_the_admin_scope(
    executor: None, stand: Stand
) -> None:
    _enable(stand, disabled_groups=[])
    full = _token(stand, _ADMIN, ["mcp", "mcp:admin"])
    plain = _token(stand, _ADMIN, ["mcp"])
    args = {"version": _NEXT, "confirm": True, "accept_risk": True}

    visible = {t["name"] for t in _rpc(stand, full, "tools/list").json()["result"]["tools"]}
    off = _call(stand, full, _START, args)

    assert "admin_update_status" in visible
    assert _START not in visible
    assert off["_meta"]["code"] == "tool_disabled"

    _enable(stand, enabled_dangerous=[_START])

    assert _START in {t["name"] for t in _rpc(stand, full, "tools/list").json()["result"]["tools"]}
    for name, call_args in ((_START, args), ("admin_update_status", {}), ("admin_update_check", {})):
        assert _call(stand, plain, name, call_args)["_meta"]["code"] == "tool_disabled"
    assert stand.admin().get("/api/admin/updates/runs").json()["total"] == 0
