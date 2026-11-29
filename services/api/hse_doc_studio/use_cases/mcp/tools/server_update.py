"""Админские тулы обновления сервера (только облако): то же, что раздел админки «Обновления».

- `admin_update_status`: версии, можно ли обновиться и почему нет, ход и журнал идущего или последнего запуска;
- `admin_update_check`: кнопка «Проверить сейчас» (список релизов обновляется раз в несколько часов, свежий релиз без
  проверки агент не увидит);
- `admin_update_start`: кнопка «Обновить сейчас». Опасный: по умолчанию выключен (docs/design/mcp.md, M6 и M7).

Все три зовут `UpdateAdmin`, тот же вход, что у `/api/admin/updates`: роль проверяется на каждый вызов, отказы,
подтверждение риска и аудит те же; в деталях аудита добавляется `via: mcp`. Отката, отката на выбранную версию, отмены
запуска и смены политики через MCP нет.

Обновление перезапускает сам сервер, поэтому запуск возвращается сразу: апдейтер забирает его своим опросом, а ход
читается повторными вызовами `admin_update_status`.
"""

from __future__ import annotations

from hse_doc_studio.core.access.context import require_actor
from hse_doc_studio.core.agent.entities import AgentToolContext, ToolResult, ToolSpec
from hse_doc_studio.core.enums import ToolKind
from hse_doc_studio.core.i18n import localized_error
from hse_doc_studio.core.server_update.entities import ReleaseInfo, UpdateRun, Verify
from hse_doc_studio.core.server_update.redact import redact
from hse_doc_studio.core.server_update.status import UpdatePlan, UpdateStatus
from hse_doc_studio.core.update.services import is_newer
from hse_doc_studio.use_cases.mcp.tools._base import McpTool, bool_arg, json_result, optional_text, text_arg
from hse_doc_studio.use_cases.mcp.tools.pack_view import CONFIRM_PROP, confirmed
from hse_doc_studio.use_cases.server_update.admin import UpdateAdmin

# Пометка в деталях аудита обновления: действие пришло через MCP, а не из админки.
_VIA = "mcp"
# Сколько последних событий журнала запуска отдавать модели.
_EVENTS = 60
_KUBERNETES = "kubernetes"


def _release(release: ReleaseInfo) -> dict[str, object]:
    return {
        "version": release.version,
        "date": release.date,
        "notes": list(release.notes),
        "has_digest": bool(release.digests_url),
    }


def _schema_changed(run: UpdateRun) -> bool | None:
    """None: апдейтер ещё не сообщил ревизии базы."""
    if run.from_revision is None or run.to_revision is None:
        return None
    return run.from_revision != run.to_revision


def _run(run: UpdateRun) -> dict[str, object]:
    """Запуск как в админке: тексты исполнителя только очищенные (`redact`)."""
    events = run.events[-_EVENTS:]
    return {
        "id": run.id,
        "kind": run.kind,
        "trigger": run.trigger,
        "status": run.status,
        "finished": not run.active,
        "phase": run.phase,
        "from_version": run.from_version,
        "to_version": run.to_version,
        "schema_changed": _schema_changed(run),
        "created_at": run.created_at,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "duration_s": run.duration_s,
        "requested_by_name": run.requested_by_name,
        "error_code": run.error_code,
        "error": redact(run.error) if run.error else None,
        "events_omitted": len(run.events) - len(events),
        "events": [{"at": e.at, "phase": e.phase, "level": e.level, "message": redact(e.message)} for e in events],
    }


def _blockers(status: UpdateStatus) -> list[dict[str, str]]:
    """Почему кнопка «Обновить сейчас» недоступна; коды те же, что у отказов `/api/admin/updates/runs`."""
    found: list[tuple[str, str, str]] = []
    if not status.executor_enabled:
        found.append(
            (
                "executor_unavailable",
                "Исполнитель обновлений не подключён: версию ставит оператор вручную (docker compose или helm).",
                "The update executor is not connected: an operator installs versions by hand (docker compose or helm).",
            )
        )
    elif not status.updater_online:
        found.append(("updater_offline", "Сервис-апдейтер не отвечает.", "The updater service does not answer."))
    if status.active_run is not None:
        found.append(("already_running", "Уже идёт запуск (active_run).", "A run is already in progress (active_run)."))
    if status.available is None:
        found.append(
            (
                "nothing_to_update",
                "В списке релизов нет версии новее установленной (свежий релиз: admin_update_check).",
                "The release list has no version newer than the installed one (a fresh release: admin_update_check).",
            )
        )
    return [{"code": code, "message": localized_error(ru, en)} for code, ru, en in found]


def _warnings(  # noqa: PLR0913 — признаки установки перечислены явно
    *, executor: str, full_backup: bool, risk_required: bool, waiver_reason: str | None, no_digest: bool
) -> list[dict[str, str]]:
    found: list[tuple[str, str, str]] = []
    if executor == _KUBERNETES:
        found.append(
            (
                "no_database_snapshot",
                (
                    "Kubernetes: снимка базы нет. Если миграции изменят схему, а новая версия не поднимется, образ не "
                    "откатится и понадобятся ручные действия. Меняется ли схема, станет известно только в ходе запуска."
                ),
                (
                    "Kubernetes: there is no database snapshot. If migrations change the schema and the new version "
                    "does not start, the image is not rolled back and manual work is needed. Whether the schema "
                    "changes is only known during the run."
                ),
            )
        )
    if not full_backup:
        found.append(
            (
                "no_full_backup",
                "Полного бэкапа перед обновлением не будет (нет назначения в «Бэкапах» или он выключен в политике).",
                "There will be no full backup before the update (no backup destination, or it is off in the policy).",
            )
        )
    if risk_required:
        found.append(
            (
                "risk_acceptance_required",
                "Запуск требует accept_risk: true: полного бэкапа не будет, а базу откатить нельзя.",
                "Starting needs accept_risk: true: there is no full backup and the database cannot be rolled back.",
            )
        )
    if waiver_reason is not None:
        found.append(
            (
                "backups_off_on_purpose",
                f"Риск принят в самодиагностике («бэкапы отключены осознанно»): {waiver_reason}",
                f"The risk is accepted in self-diagnostics (backups are off on purpose): {waiver_reason}",
            )
        )
    if no_digest:
        found.append(
            (
                "digest_missing",
                "У релиза нет опубликованного дайджеста образа: обновление с проверкой образа не пройдёт.",
                "The release publishes no image digest: an update with image verification will fail.",
            )
        )
    return [{"code": code, "message": localized_error(ru, en)} for code, ru, en in found]


def _status_view(status: UpdateStatus) -> dict[str, object]:
    executor = status.executor if status.executor_enabled else "none"
    full_backup = status.settings.backup_first and status.backup_destination_configured
    blockers = _blockers(status)
    waiver = status.backups_accepted
    available = status.available
    return {
        "current_version": status.current_version,
        "available": _release(available) if available else None,
        "newer_versions": [r.version for r in status.releases if is_newer(r.version, status.current_version)],
        "releases_checked_at": status.checked_at,
        "check_error": redact(status.check_error) if status.check_error else None,
        "executor": executor,
        "updater": {
            "online": status.updater_online,
            "version": status.updater_version,
            "seen_at": status.updater_seen_at,
        },
        "can_update": not blockers,
        "blockers": blockers,
        "risk_acceptance_required": status.risk_confirmation_required,
        "backup_destination_configured": status.backup_destination_configured,
        "full_backup_before_update": full_backup,
        "warnings": _warnings(
            executor=executor,
            full_backup=full_backup,
            risk_required=status.risk_confirmation_required,
            waiver_reason=waiver.reason if waiver else None,
            no_digest=available is not None and not available.digests_url and status.settings.verify is not Verify.none,
        ),
        "auto_update_enabled": status.auto_update_enabled,
        "active_run": _run(status.active_run) if status.active_run else None,
        "last_run": _run(status.last_run) if status.last_run else None,
    }


def _plan_view(plan: UpdatePlan) -> dict[str, object]:
    risk = plan.risk_confirmation_required
    hint_ru = "Ничего не запущено. Покажите человеку, что произойдёт, и вызовите с confirm: true"
    hint_en = "Nothing was started. Show the person what will happen and call with confirm: true"
    if risk:
        hint_ru += " и accept_risk: true, только если человек явно согласился на риск из warnings"
        hint_en += " and accept_risk: true, only if the person explicitly accepted the risk listed in warnings"
    return {
        "confirm_required": True,
        "from_version": plan.current_version,
        "to_version": plan.target.version,
        "release": _release(plan.target),
        "executor": plan.executor,
        "full_backup_before_update": plan.full_backup,
        "database_snapshot_by_updater": plan.executor != _KUBERNETES,
        "image_verification": plan.settings.verify,
        "risk_acceptance_required": risk,
        "warnings": _warnings(
            executor=plan.executor,
            full_backup=plan.full_backup,
            risk_required=risk,
            waiver_reason=plan.waiver.reason if plan.waiver else None,
            no_digest=not plan.target.digests_url and plan.settings.verify is not Verify.none,
        ),
        "downtime": localized_error(
            "Апдейтер остановит api, применит миграции и поднимет новую версию. Студия и MCP будут недоступны, "
            "обычно 1–3 минуты плюс миграции, иногда до 15 минут.",
            "The updater stops the api, applies migrations and starts the new version. The Studio and MCP are "
            "unavailable, usually 1–3 minutes plus migrations, sometimes up to 15 minutes.",
        ),
        "hint": localized_error(hint_ru + ".", hint_en + "."),
    }


class _UpdateTool(McpTool):
    requires_project = False

    async def _admin(self) -> UpdateAdmin:
        return await self._deps.get(UpdateAdmin)


class AdminUpdateStatusTool(_UpdateTool):
    spec = ToolSpec(
        name="admin_update_status",
        description=(
            "Админ: состояние обновления сервера Студии (раздел админки «Обновления»), только чтение. current_version, "
            "available (самая новая версия и заметки), can_update и blockers (почему нельзя: executor_unavailable, "
            "updater_offline, already_running, nothing_to_update), risk_acceptance_required, "
            "backup_destination_configured, warnings (нет бэкапа, нет снимка базы, нет дайджеста), active_run и "
            "last_run с этапом (phase), исходом (status), ошибкой и журналом events. С run_id добавляет этот запуск "
            "в поле run. Во время обновления сервер перезапускается: вызов может не пройти или соединение оборваться. "
            "Это ожидаемо: повторяйте этот тул раз в 30–60 секунд до 15 минут (если клиент сам не переподключился, "
            "переподключите MCP-сервер), пока run.finished не станет true."
        ),
        parameters={
            "type": "object",
            "properties": {"run_id": {"type": "string", "description": "Запуск из admin_update_start"}},
        },
    )
    kind = ToolKind.read

    async def handle(self, ctx: AgentToolContext, args: dict[str, object]) -> ToolResult:
        admin = await self._admin()
        actor = require_actor()
        view = _status_view(await admin.status(actor))
        run_id = optional_text(args, "run_id")
        if run_id is not None:
            view["run"] = _run(await admin.run(actor, run_id))
        return json_result(view)


class AdminUpdateCheckTool(_UpdateTool):
    spec = ToolSpec(
        name="admin_update_check",
        description=(
            "Админ: «Проверить сейчас», спросить список релизов и вернуть состояние, как admin_update_status. Нужен, "
            "когда релиз только что вышел: сам список обновляется раз в несколько часов. Ничего не устанавливает."
        ),
        parameters={"type": "object", "properties": {}},
    )
    kind = ToolKind.exec_

    async def handle(self, ctx: AgentToolContext, args: dict[str, object]) -> ToolResult:
        status = await (await self._admin()).check(require_actor(), via=_VIA)
        return json_result(_status_view(status))


class AdminUpdateStartTool(_UpdateTool):
    spec = ToolSpec(
        name="admin_update_start",
        description=(
            "Админ: «Обновить сейчас», обновить сервер Студии до версии version (из admin_update_status, поле "
            "available или newer_versions). ПЕРЕЗАПУСКАЕТ СЕРВЕР: Студия на несколько минут недоступна всем. Без "
            "confirm: true ничего не запускает и описывает, что произойдёт. Если risk_acceptance_required (полного "
            "бэкапа не будет, а базу откатить нельзя), нужен accept_risk: true, и только после явного согласия "
            "человека. Отката через MCP нет. Возвращает run_id сразу после постановки запуска, не дожидаясь конца. "
            "Дальше читайте admin_update_status с run_id раз в 30–60 секунд: во время перезапуска соединение MCP "
            "оборвётся и вызовы будут падать до 15 минут, это ожидаемо; переподключитесь и повторяйте. Итог: "
            "run.status succeeded, rolled_back, failed (нужны ручные действия) или cancelled, а current_version равна "
            "новой версии. Если ответ на запуск потерялся, не запускайте повторно вслепую: сначала "
            "admin_update_status."
        ),
        parameters={
            "type": "object",
            "properties": {
                "version": {"type": "string", "description": "Версия из списка релизов, например 1.2.3 (без v)"},
                "confirm": CONFIRM_PROP,
                "accept_risk": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "Согласие человека, что полного бэкапа не будет, а базу откатить нельзя "
                        "(переключатель «Я понимаю» в окне обновления)"
                    ),
                },
            },
            "required": ["version"],
        },
    )
    kind = ToolKind.exec_

    async def handle(self, ctx: AgentToolContext, args: dict[str, object]) -> ToolResult:
        admin = await self._admin()
        actor = require_actor()
        version = text_arg(args, "version")
        if not confirmed(args):
            return json_result(_plan_view(await admin.preview(actor, version)))
        run = await admin.start(actor, version, accept_risk=bool_arg(args, "accept_risk", False), via=_VIA)
        return json_result(
            {
                "started": True,
                "run_id": run.id,
                "status": run.status,
                "from_version": run.from_version,
                "to_version": run.to_version,
                "hint": localized_error(
                    "Запуск поставлен. Сервер перезапустится: читайте admin_update_status с этим run_id раз в 30–60 "
                    "секунд; ошибки соединения во время перезапуска ожидаемы.",
                    "The run is queued. The server will restart: read admin_update_status with this run_id every 30–60 "
                    "seconds; connection errors during the restart are expected.",
                ),
            }
        )
