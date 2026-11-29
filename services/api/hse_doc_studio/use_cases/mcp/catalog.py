"""Каталог тулов MCP: правило на каждый тул и сборка определений из агента и `use_cases/mcp/tools`.

Таблица `MCP_TOOL_RULES` единственное место, где сказано, какое право нужно туле, в какой он группе и опасен ли
(docs/design/mcp.md, раздел 5). Тесты сверяют её с обработчиками: тул без записи в каталог не попадает, запись без
обработчика роняет сборку каталога.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any

from hse_doc_studio.core.access.actions import Action
from hse_doc_studio.core.agent.entities import ToolSpec
from hse_doc_studio.core.agent.tools import ToolDefinition
from hse_doc_studio.core.enums import ToolKind
from hse_doc_studio.core.mcp.entities import MCP_PACKS_SCOPE, MCP_SIGN_SCOPE, McpToolGroup, McpToolMeta
from hse_doc_studio.core.mcp.protocols import IDependencyResolver
from hse_doc_studio.core.rate_limit import (
    COMPILE,
    GIT_SYNC,
    INVITE,
    PACK_ATLAS,
    PACK_IMPACT,
    PACK_OUTCOME,
    PACK_OUTCOME_LINT,
    UPLOAD,
    RateRule,
)
from hse_doc_studio.use_cases.chat._registry import ToolRegistry
from hse_doc_studio.use_cases.mcp.tools import access as access_tools
from hse_doc_studio.use_cases.mcp.tools import (
    admin,
    build,
    cloud,
    documents,
    files,
    git,
    pack_changes,
    pack_edit,
    pack_forms,
    pack_git,
    pack_help,
    pack_outcome,
    pack_outcome_compare,
    pack_scenarios,
    pack_signatures,
    pack_workspaces,
    packs,
    people,
    projects,
    review,
    server_update,
    signing_route,
    submission,
)
from hse_doc_studio.use_cases.mcp.tools import template as template_tools
from hse_doc_studio.use_cases.mcp.tools._base import PROJECT_ID_SCHEMA, McpTool
from hse_doc_studio.use_cases.mcp.tools.compile_document import CompileDocumentTool
from hse_doc_studio.use_cases.mcp.tools.fields import ListProjectFieldsTool

# Записи, которые HTTP пропускает и в проект «только для чтения» (api/guards.py `_ALLOWED_SUFFIXES` и DELETE):
# откат к снимку, выборка из git-remote и удаление проекта.
_WRITE_GUARD_EXEMPT = frozenset({"vcs_restore", "git_fetch", "delete_project"})


class Touch(StrEnum):
    """Что меняет тул правки или сборки: по этому к ответу добавляется `signing_note`, если задет документ идущего
    маршрута подписания (docs/design/signing-route.md, 12.10)."""

    paths = "paths"  # файлы из `path_args`: файл в папке документа задевает его, общий файл все документы
    doc = "doc"  # документ из аргумента `doc_id`
    project = "project"  # проект целиком: поля, обновление шаблона, история и git


@dataclass(frozen=True, slots=True)
class McpToolRule:
    meta: McpToolMeta
    # Право на проект; None значит, что тул работает вне проекта (список проектов, админка).
    action: Action | None = None
    # Аргументы с путями файлов: каждый проверяется как область права.
    path_args: tuple[str, ...] = ()
    # Аргументы с id экземпляра `<база>--<автор>` (документ): область права слаг автора, как у HTTP.
    instance_args: tuple[str, ...] = ()
    # Правило частоты маршрута, которому тул соответствует.
    rate: RateRule | None = None
    # Отдельное право токена сверх `mcp` (подпись комплекта: `sign`); без него тула не видно.
    scope: str | None = None
    # Что тул правит или собирает: пометка `signing_note` о документах на подписании; None у остальных.
    touches: Touch | None = None

    @property
    def name(self) -> str:
        return self.meta.name

    @property
    def needs_project(self) -> bool:
        return self.action is not None

    @property
    def guards_write(self) -> bool:
        return self.needs_project and not self.meta.read_only and self.name not in _WRITE_GUARD_EXEMPT


def _rule(  # noqa: PLR0913 — строка таблицы
    name: str,
    group: McpToolGroup,
    kind: ToolKind,
    action: Action | None = None,
    *,
    path_args: tuple[str, ...] = (),
    instance_args: tuple[str, ...] = (),
    dangerous: bool = False,
    server_only: bool = False,
    local_only: bool = False,
    rate: RateRule | None = None,
    scope: str | None = None,
    touches: Touch | None = None,
) -> McpToolRule:
    admin_tool = group is McpToolGroup.admin
    meta = McpToolMeta(
        name=name,
        group=group,
        kind=kind,
        dangerous=dangerous,
        server_only=server_only or admin_tool,
        local_only=local_only,
        admin=admin_tool,
    )
    return McpToolRule(
        meta=meta,
        action=action,
        path_args=path_args,
        instance_args=instance_args,
        rate=rate,
        scope=scope,
        touches=touches,
    )


_R, _W, _X = ToolKind.read, ToolKind.write, ToolKind.exec_
_G = McpToolGroup
_PATHS, _DOC, _PROJECT = Touch.paths, Touch.doc, Touch.project

MCP_TOOL_RULES: tuple[McpToolRule, ...] = (
    _rule("whoami", _G.account, _R),
    # Проекты
    _rule("list_projects", _G.projects, _R),
    _rule("get_project", _G.projects, _R, Action.PROJECT_VIEW),
    _rule("list_templates", _G.projects, _R),
    _rule("create_project", _G.projects, _X),
    _rule("list_project_fields", _G.projects, _R, Action.PROJECT_VIEW),
    _rule("set_project_meta", _G.projects, _W, Action.PROJECT_SETTINGS, touches=_PROJECT),
    _rule("set_project_people", _G.projects, _W, Action.PROJECT_SETTINGS, touches=_PROJECT),
    _rule("set_language", _G.projects, _W, Action.PROJECT_SETTINGS, touches=_PROJECT),
    _rule("delete_project", _G.projects, _X, Action.PROJECT_DELETE, dangerous=True),
    _rule("clone_cloud_project", _G.projects, _X, local_only=True, rate=GIT_SYNC),
    # Обновление шаблона: статус видит участник, план и применение как у маршрутов template-update
    _rule("template_update_status", _G.projects, _R, Action.PROJECT_VIEW),
    _rule("plan_template_update", _G.projects, _X, Action.TEMPLATE_MANAGE),
    _rule("apply_template_update", _G.projects, _X, Action.TEMPLATE_MANAGE, touches=_PROJECT),
    # Доступ к проекту: те же права, что у маршрутов панели «Доступ»; локально доступа нет
    _rule("list_project_access", _G.projects, _R, Action.PROJECT_VIEW, server_only=True),
    _rule("invite_to_project", _G.projects, _W, Action.ACCESS_MANAGE, server_only=True, rate=INVITE),
    _rule("revoke_project_invitation", _G.projects, _W, Action.ACCESS_MANAGE, server_only=True),
    _rule("remove_project_member", _G.projects, _W, Action.PROJECT_SETTINGS, server_only=True),
    # Документы и файлы. `touches`: к ответу правки и сборки документа на подписании добавляется `signing_note`
    # (docs/design/signing-route.md, 12.10); это не отказ.
    _rule("list_documents", _G.files, _R, Action.PROJECT_VIEW),
    _rule("set_document_variant", _G.files, _W, Action.FILES_WRITE, instance_args=("doc_id",), touches=_DOC),
    _rule("list_files", _G.files, _R, Action.SOURCES_READ),
    _rule("read_tex", _G.files, _R, Action.FILES_READ, path_args=("path",)),
    _rule("read_pdf", _G.files, _R, Action.FILES_READ, path_args=("path",)),
    _rule("grep_project", _G.files, _R, Action.SOURCES_READ),
    _rule("edit_tex", _G.files, _W, Action.FILES_WRITE, path_args=("path",), rate=UPLOAD, touches=_PATHS),
    _rule("write_file", _G.files, _W, Action.FILES_WRITE, path_args=("path",), rate=UPLOAD, touches=_PATHS),
    _rule("move_file", _G.files, _W, Action.FILES_WRITE, path_args=("src", "dst"), touches=_PATHS),
    _rule("delete_file", _G.files, _W, Action.FILES_WRITE, path_args=("path",), dangerous=True, touches=_PATHS),
    # Сборка
    _rule("compile_document", _G.build, _X, Action.BUILD_RUN, rate=COMPILE, touches=_DOC),
    _rule("list_compiles", _G.build, _R, Action.OUTPUT_READ),
    _rule("get_compile", _G.build, _R, Action.OUTPUT_READ),
    _rule("cancel_compile", _G.build, _X, Action.BUILD_RUN),
    # Проверки и требования
    _rule("list_check_findings", _G.checks, _R, Action.OUTPUT_READ),
    _rule("run_checks", _G.checks, _X, Action.BUILD_RUN, rate=COMPILE),
    _rule("list_check_rules", _G.checks, _R, Action.OUTPUT_READ),
    _rule("normcontrol_report", _G.checks, _R, Action.OUTPUT_READ),
    _rule("trace_requirements", _G.checks, _R, Action.PROJECT_VIEW),
    _rule("preview_requirements_format", _G.checks, _R, Action.PROJECT_VIEW),
    _rule("set_requirements_format", _G.checks, _W, Action.PROJECT_SETTINGS),
    # Ревью (сценарии сами проверяют COMMENT и автора)
    _rule("list_review_threads", _G.review, _R, Action.SOURCES_READ, server_only=True),
    _rule("create_review_thread", _G.review, _W, Action.COMMENT, server_only=True),
    _rule("reply_review_thread", _G.review, _W, Action.COMMENT, server_only=True),
    _rule("set_review_thread_status", _G.review, _W, Action.COMMENT, server_only=True),
    # История и git
    _rule("vcs_status", _G.history, _R, Action.SOURCES_READ),
    _rule("vcs_list_history", _G.history, _R, Action.SOURCES_READ),
    _rule("vcs_diff", _G.history, _R, Action.SOURCES_READ),
    _rule("vcs_save_snapshot", _G.history, _W, Action.HISTORY_WRITE),
    _rule("vcs_restore", _G.history, _X, Action.HISTORY_REWRITE, dangerous=True, touches=_PROJECT),
    _rule("git_status", _G.history, _R, Action.SOURCES_READ),
    _rule("git_fetch", _G.history, _X, Action.HISTORY_WRITE, rate=GIT_SYNC),
    _rule("git_sync", _G.history, _X, Action.HISTORY_REWRITE, dangerous=True, rate=GIT_SYNC, touches=_PROJECT),
    # Сдача и подписи
    _rule("list_submission_profiles", _G.submission, _R, Action.PROJECT_VIEW),
    # Срок контрольной точки (signing-route.md, 16.8): настройка проекта, людей не уведомляет и легко исправляется,
    # поэтому не опасный. Документы и сборку не меняет, поэтому без `touches`: пометка о маршруте ни к чему.
    _rule("set_checkpoint_deadline", _G.submission, _W, Action.SUBMISSION_CREATE),
    _rule("list_submissions", _G.submission, _R, Action.SUBMISSION_READ),
    _rule("package_project", _G.submission, _X, Action.SUBMISSION_CREATE),
    _rule("list_signatures", _G.submission, _R, Action.OUTPUT_READ),
    _rule("get_signature_plan", _G.submission, _R, Action.OUTPUT_READ),
    # Подпись комплекта своим ключом: право SIGN на каждый слот проверяет сценарий, а тул опасный (M6).
    _rule("sign_submission", _G.submission, _X, Action.OUTPUT_READ, dangerous=True, scope=MCP_SIGN_SCOPE),
    # Маршрут подписания (только сервер): ход и свои задачи читаются, отправка опасная; согласовать, подписать и
    # вернуть на доработку через MCP нельзя (docs/design/signing-route.md, 6.8).
    _rule("get_signing_route", _G.submission, _R, Action.OUTPUT_READ, server_only=True),
    _rule("list_signing_tasks", _G.submission, _R, server_only=True),
    # Отправка создаёт черновик тем же сценарием, что кнопка, и применяет пресет точки (места из шаблона, M25). Без
    # `touches`: места пишутся до отправки и входят в версию на подписи, пометка `signing_note` была бы неправдой.
    _rule("send_for_signing", _G.submission, _X, Action.SUBMISSION_CREATE, dangerous=True, server_only=True),
    # Студия шаблонов (template-studio.md, раздел 11): вне проекта, токену нужна область `packs`, видны только тому,
    # кому открыт раздел (`IMcpToolGate`); права на пространство и защиту выпущенных проверяют сценарии раздела.
    _rule("pack_list_workspaces", _G.packs, _R, scope=MCP_PACKS_SCOPE),
    _rule("pack_read", _G.packs, _R, scope=MCP_PACKS_SCOPE),
    _rule("pack_read_file", _G.packs, _R, scope=MCP_PACKS_SCOPE),
    _rule("pack_write_file", _G.packs, _W, rate=UPLOAD, scope=MCP_PACKS_SCOPE),
    _rule("pack_lint", _G.packs, _R, scope=MCP_PACKS_SCOPE),
    _rule("pack_classify", _G.packs, _R, scope=MCP_PACKS_SCOPE),
    # Пак и шаблон с нуля (раздел 8, срез T15): заготовка «Минимальный» или копия версии.
    _rule("pack_scaffold_options", _G.packs, _R, scope=MCP_PACKS_SCOPE),
    _rule("pack_create", _G.packs, _W, scope=MCP_PACKS_SCOPE),
    _rule("pack_new_template", _G.packs, _W, scope=MCP_PACKS_SCOPE),
    _rule("pack_preview_build", _G.packs, _X, rate=COMPILE, scope=MCP_PACKS_SCOPE),
    _rule("pack_preview_read", _G.packs, _R, scope=MCP_PACKS_SCOPE),
    _rule("pack_set_placement", _G.packs, _W, scope=MCP_PACKS_SCOPE),
    _rule("pack_new_version", _G.packs, _W, scope=MCP_PACKS_SCOPE),
    _rule("pack_version_notes", _G.packs, _W, scope=MCP_PACKS_SCOPE),
    _rule("pack_release", _G.packs, _W, scope=MCP_PACKS_SCOPE),
    _rule("pack_git_status", _G.packs, _R, scope=MCP_PACKS_SCOPE),
    # Результат версии без сборки PDF (template-studio-outcome.md, 4.7, срез O3): только чтение, частота как у
    # эндпоинтов `outcome/inputs` и `outcome` (20 в секунду на человека).
    _rule("pack_outcome_inputs", _G.packs, _R, rate=PACK_OUTCOME, scope=MCP_PACKS_SCOPE),
    _rule("pack_outcome", _G.packs, _R, rate=PACK_OUTCOME, scope=MCP_PACKS_SCOPE),
    # Линтер результата и покрытие правил сценариями (срез O8): частота как у маршрута `outcome/lint`.
    _rule("pack_outcome_lint", _G.packs, _R, rate=PACK_OUTCOME_LINT, scope=MCP_PACKS_SCOPE),
    # Сравнения результата (срез O7): `compare` считает два результата (правило расчёта), `impact` каждый сценарий
    # на базе и в рабочем дереве (6 в минуту на человека, как у эндпоинта).
    _rule("pack_outcome_compare", _G.packs, _R, rate=PACK_OUTCOME, scope=MCP_PACKS_SCOPE),
    _rule("pack_outcome_impact", _G.packs, _R, rate=PACK_IMPACT, scope=MCP_PACKS_SCOPE),
    # Студия шаблонов «вровень с интерфейсом» (pack-studio parity): git по шагам, пространства, сценарии, обзоры
    # результата, точечные правки и формы. Права, область `packs` и защита выпущенных версий у сценариев раздела.
    _rule("pack_help", _G.packs, _R, scope=MCP_PACKS_SCOPE),
    _rule("pack_tree", _G.packs, _R, scope=MCP_PACKS_SCOPE),
    _rule("pack_model", _G.packs, _R, scope=MCP_PACKS_SCOPE),
    _rule("pack_hints", _G.packs, _R, scope=MCP_PACKS_SCOPE),
    _rule("pack_doc_library", _G.packs, _R, scope=MCP_PACKS_SCOPE),
    _rule("pack_submission", _G.packs, _R, scope=MCP_PACKS_SCOPE),
    _rule("pack_submission_edit", _G.packs, _W, scope=MCP_PACKS_SCOPE),
    _rule("pack_patch_yaml", _G.packs, _W, rate=UPLOAD, scope=MCP_PACKS_SCOPE),
    _rule("pack_move_file", _G.packs, _W, rate=UPLOAD, scope=MCP_PACKS_SCOPE),
    _rule("pack_delete_file", _G.packs, _W, scope=MCP_PACKS_SCOPE),
    _rule("pack_model_action", _G.packs, _W, scope=MCP_PACKS_SCOPE),
    _rule("pack_git_branches", _G.packs, _R, rate=GIT_SYNC, scope=MCP_PACKS_SCOPE),
    _rule("pack_git_branch", _G.packs, _W, scope=MCP_PACKS_SCOPE),
    _rule("pack_git_commit", _G.packs, _W, scope=MCP_PACKS_SCOPE),
    _rule("pack_git_diff", _G.packs, _R, scope=MCP_PACKS_SCOPE),
    _rule("pack_git_checks", _G.packs, _R, rate=GIT_SYNC, scope=MCP_PACKS_SCOPE),
    _rule("pack_git_merge_base", _G.packs, _W, rate=GIT_SYNC, scope=MCP_PACKS_SCOPE),
    _rule("pack_git_start_over", _G.packs, _W, scope=MCP_PACKS_SCOPE),
    _rule("pack_list_credentials", _G.packs, _R, scope=MCP_PACKS_SCOPE),
    _rule("pack_workspace_create", _G.packs, _W, rate=GIT_SYNC, scope=MCP_PACKS_SCOPE),
    _rule("pack_workspace_refresh", _G.packs, _W, rate=GIT_SYNC, scope=MCP_PACKS_SCOPE),
    _rule("pack_workspace_delete", _G.packs, _W, scope=MCP_PACKS_SCOPE),
    _rule("pack_official", _G.packs, _R, scope=MCP_PACKS_SCOPE),
    _rule("pack_official_open", _G.packs, _W, rate=GIT_SYNC, scope=MCP_PACKS_SCOPE),
    _rule("pack_catalog", _G.packs, _W, scope=MCP_PACKS_SCOPE),
    _rule("pack_scenario_list", _G.packs, _R, scope=MCP_PACKS_SCOPE),
    _rule("pack_scenario_write", _G.packs, _W, rate=UPLOAD, scope=MCP_PACKS_SCOPE),
    _rule("pack_scenario_delete", _G.packs, _W, scope=MCP_PACKS_SCOPE),
    _rule("pack_scenario_run", _G.packs, _R, rate=PACK_OUTCOME, scope=MCP_PACKS_SCOPE),
    _rule("pack_outcome_atlas", _G.packs, _R, rate=PACK_ATLAS, scope=MCP_PACKS_SCOPE),
    _rule("pack_outcome_explain", _G.packs, _R, rate=PACK_OUTCOME, scope=MCP_PACKS_SCOPE),
    _rule("pack_outcome_matrix", _G.packs, _R, rate=PACK_IMPACT, scope=MCP_PACKS_SCOPE),
    # Студия шаблонов целиком (pack-studio-mcp.md): свод панели «Изменения» и следующий шаг; хостинг спрашивается
    # только у открытого запроса, частота как у `pack_git_checks`.
    _rule("pack_changes", _G.packs, _R, rate=GIT_SYNC, scope=MCP_PACKS_SCOPE),
    # Правила проверки формой (`.../checks`) и номер версии (`renumber`, `move-edits`): записи черновика, как маршруты.
    _rule("pack_checks", _G.packs, _W, rate=UPLOAD, scope=MCP_PACKS_SCOPE),
    _rule("pack_version_number", _G.packs, _W, scope=MCP_PACKS_SCOPE),
    # Места подписей агентом (pack-studio-mcp.md, раздел 4): растр PDF сборки, частота как у сборки.
    _rule("pack_signature_render", _G.packs, _R, rate=COMPILE, scope=MCP_PACKS_SCOPE),
    _rule("pack_signature_check", _G.packs, _R, rate=COMPILE, scope=MCP_PACKS_SCOPE),
    # Push и PR на хостинге доступом пространства: внешнее действие, как синхронизация проекта с git-remote.
    _rule("pack_propose", _G.packs, _X, dangerous=True, rate=GIT_SYNC, scope=MCP_PACKS_SCOPE),
    # Админка (сценарии сами требуют админа установки)
    _rule("admin_list_users", _G.admin, _R),
    _rule("admin_queue_summary", _G.admin, _R),
    _rule("admin_runner_summary", _G.admin, _R),
    _rule("admin_list_audit", _G.admin, _R),
    _rule("admin_list_mail_log", _G.admin, _R),
    _rule("admin_runner_fleet", _G.admin, _R),
    _rule("admin_runner_fleet_upgrade", _G.admin, _X, dangerous=True),
    _rule("admin_runner_fleet_cancel", _G.admin, _X),
    _rule("admin_disable_user", _G.admin, _W, dangerous=True),
    _rule("admin_enable_user", _G.admin, _W),
    _rule("admin_cancel_job", _G.admin, _X, dangerous=True),
    # Обновление сервера («Обновления»): тот же `UpdateAdmin`, что у кнопок; запуск перезапускает всю установку.
    _rule("admin_update_status", _G.admin, _R),
    _rule("admin_update_check", _G.admin, _X),
    _rule("admin_update_start", _G.admin, _X, dangerous=True),
)

RULES_BY_NAME: Mapping[str, McpToolRule] = {rule.name: rule for rule in MCP_TOOL_RULES}

# Тулы, которых нет у встроенного агента.
MCP_TOOL_CLASSES: tuple[type[McpTool], ...] = (
    projects.WhoamiTool,
    projects.GetProjectTool,
    projects.DeleteProjectTool,
    people.SetProjectPeopleTool,
    ListProjectFieldsTool,
    cloud.CloneCloudProjectTool,
    template_tools.TemplateUpdateStatusTool,
    template_tools.PlanTemplateUpdateTool,
    template_tools.ApplyTemplateUpdateTool,
    documents.SetDocumentVariantTool,
    access_tools.ListProjectAccessTool,
    access_tools.InviteToProjectTool,
    access_tools.RevokeProjectInvitationTool,
    access_tools.RemoveProjectMemberTool,
    files.ListFilesTool,
    files.WriteFileTool,
    files.MoveFileTool,
    files.DeleteFileTool,
    CompileDocumentTool,
    build.ListCompilesTool,
    build.GetCompileTool,
    build.CancelCompileTool,
    build.RunChecksTool,
    build.ListCheckRulesTool,
    build.NormcontrolReportTool,
    review.ListReviewThreadsTool,
    review.CreateReviewThreadTool,
    review.ReplyReviewThreadTool,
    review.SetReviewThreadStatusTool,
    git.GitStatusTool,
    git.GitFetchTool,
    git.GitSyncTool,
    submission.ListSubmissionProfilesTool,
    submission.SetCheckpointDeadlineTool,
    submission.ListSubmissionsTool,
    submission.ListSignaturesTool,
    submission.GetSignaturePlanTool,
    submission.SignSubmissionTool,
    signing_route.GetSigningRouteTool,
    signing_route.ListSigningTasksTool,
    signing_route.SendForSigningTool,
    packs.PackListWorkspacesTool,
    packs.PackReadTool,
    packs.PackReadFileTool,
    packs.PackWriteFileTool,
    packs.PackLintTool,
    packs.PackClassifyTool,
    packs.PackScaffoldOptionsTool,
    packs.PackCreateTool,
    packs.PackNewTemplateTool,
    packs.PackPreviewBuildTool,
    packs.PackPreviewReadTool,
    packs.PackSetPlacementTool,
    packs.PackNewVersionTool,
    packs.PackVersionNotesTool,
    packs.PackReleaseTool,
    packs.PackGitStatusTool,
    packs.PackProposeTool,
    pack_help.PackHelpTool,
    pack_edit.PackTreeTool,
    pack_edit.PackModelTool,
    pack_edit.PackHintsTool,
    pack_edit.PackDocLibraryTool,
    pack_edit.PackSubmissionTool,
    pack_edit.PackSubmissionEditTool,
    pack_edit.PackPatchYamlTool,
    pack_edit.PackMoveFileTool,
    pack_edit.PackDeleteFileTool,
    pack_edit.PackModelActionTool,
    pack_git.PackGitBranchesTool,
    pack_git.PackGitBranchTool,
    pack_git.PackGitCommitTool,
    pack_git.PackGitDiffTool,
    pack_git.PackGitChecksTool,
    pack_git.PackGitMergeBaseTool,
    pack_git.PackGitStartOverTool,
    pack_workspaces.PackListCredentialsTool,
    pack_workspaces.PackWorkspaceCreateTool,
    pack_workspaces.PackWorkspaceRefreshTool,
    pack_workspaces.PackWorkspaceDeleteTool,
    pack_workspaces.PackOfficialTool,
    pack_workspaces.PackOfficialOpenTool,
    pack_workspaces.PackCatalogTool,
    pack_scenarios.PackScenarioListTool,
    pack_scenarios.PackScenarioWriteTool,
    pack_scenarios.PackScenarioDeleteTool,
    pack_scenarios.PackScenarioRunTool,
    pack_scenarios.PackOutcomeAtlasTool,
    pack_scenarios.PackOutcomeExplainTool,
    pack_scenarios.PackOutcomeMatrixTool,
    pack_outcome.PackOutcomeInputsTool,
    pack_outcome.PackOutcomeTool,
    pack_outcome.PackOutcomeLintTool,
    pack_outcome_compare.PackOutcomeCompareTool,
    pack_outcome_compare.PackOutcomeImpactTool,
    pack_changes.PackChangesTool,
    pack_forms.PackChecksTool,
    pack_forms.PackVersionNumberTool,
    pack_signatures.PackSignatureRenderTool,
    pack_signatures.PackSignatureCheckTool,
    admin.AdminListUsersTool,
    admin.AdminQueueSummaryTool,
    admin.AdminRunnerSummaryTool,
    admin.AdminListAuditTool,
    admin.AdminListMailLogTool,
    admin.AdminRunnerFleetTool,
    admin.AdminRunnerFleetUpgradeTool,
    admin.AdminRunnerFleetCancelTool,
    admin.AdminDisableUserTool,
    admin.AdminEnableUserTool,
    admin.AdminCancelJobTool,
    server_update.AdminUpdateStatusTool,
    server_update.AdminUpdateCheckTool,
    server_update.AdminUpdateStartTool,
)


@dataclass(frozen=True, slots=True)
class McpToolEntry:
    rule: McpToolRule
    definition: ToolDefinition

    @property
    def meta(self) -> McpToolMeta:
        return self.rule.meta

    @property
    def spec(self) -> ToolSpec:
        return self.definition.spec


class McpCatalogError(LookupError):
    """Правило без обработчика или обработчик без правила: ошибка сборки, а не вызова."""


def with_project_id(spec: ToolSpec) -> ToolSpec:
    """Тулы проекта у агента берут проект из контекста чата; клиенту MCP его нужно назвать аргументом."""
    params: dict[str, Any] = dict(spec.parameters)
    properties = {"project_id": dict(PROJECT_ID_SCHEMA), **dict(params.get("properties") or {})}
    required = ["project_id", *[r for r in params.get("required") or [] if r != "project_id"]]
    return replace(spec, parameters={**params, "type": "object", "properties": properties, "required": required})


class McpCatalog:
    """Все тулы MCP в порядке таблицы; локально без серверных (ревью, админка), в облаке без локальных."""

    def __init__(self, registry: ToolRegistry, deps: IDependencyResolver, *, server_mode: bool) -> None:
        definitions: dict[str, ToolDefinition] = {d.spec.name: d for d in registry.all()}
        for cls in MCP_TOOL_CLASSES:
            definition = cls(deps).definition()
            if definition.spec.name not in RULES_BY_NAME:
                raise McpCatalogError(definition.spec.name)
            definitions[definition.spec.name] = definition
        entries: list[McpToolEntry] = []
        for rule in MCP_TOOL_RULES:
            if (rule.meta.server_only and not server_mode) or (rule.meta.local_only and server_mode):
                continue
            definition = definitions.get(rule.name)
            if definition is None:
                raise McpCatalogError(rule.name)
            if rule.needs_project:
                definition = replace(definition, spec=with_project_id(definition.spec))
            entries.append(McpToolEntry(rule=rule, definition=definition))
        self._entries = entries
        self._by_name = {e.rule.name: e for e in entries}

    def all(self) -> Sequence[McpToolEntry]:
        return self._entries

    def get(self, name: str) -> McpToolEntry | None:
        return self._by_name.get(name)
