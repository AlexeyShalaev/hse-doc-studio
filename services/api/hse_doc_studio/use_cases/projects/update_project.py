from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

import structlog

from hse_doc_studio.core.entities import Project
from hse_doc_studio.core.enums import Lang, ProjectStaffing
from hse_doc_studio.core.repositories import (
    IProjectIndexRepository,
    IProjectRepository,
)
from hse_doc_studio.core.team import keep_stored_slugs, normalize_team_authors
from hse_doc_studio.core.value_objects import Author, ChecksOverride, Person
from hse_doc_studio.use_cases.projects.get_project import GetProjectInput, GetProjectUC
from hse_doc_studio.use_cases.template_update.auto_render import AutoRenderService

logger = structlog.get_logger()

_MISSING = object()


@dataclass
class UpdateProjectInput:
    project_id: UUID
    name: str | None = None
    lang: Lang | None = None
    meta: dict[str, Any] | None = None
    # Ключи project.meta, которые нужно удалить (после слияния с `meta`): поле возвращается к значению шаблона.
    meta_unset: tuple[str, ...] = ()
    authors: list[Author] | None = None
    supervisor: Person | None = _MISSING  # type: ignore[assignment]
    co_supervisor: Person | None = _MISSING  # type: ignore[assignment]
    academic_supervisor: Person | None = _MISSING  # type: ignore[assignment]
    pinned: bool | None = None
    archived: bool | None = None
    checks_override: ChecksOverride | None = None


@dataclass
class UpdateProjectOutput:
    project: Project


class UpdateProjectUC:
    def __init__(
        self,
        project_repo: IProjectRepository,
        project_index_repo: IProjectIndexRepository,
        auto_render: AutoRenderService | None = None,
    ) -> None:
        self._project_repo = project_repo
        self._project_index_repo = project_index_repo
        self._get_uc = GetProjectUC(project_repo, project_index_repo)
        # Презентации pptx и RevealJS, которые студент не правил, перерисовываются с новыми данными сразу.
        self._auto_render = auto_render

    async def execute(self, inp: UpdateProjectInput) -> UpdateProjectOutput:  # noqa: C901, PLR0912
        result = await self._get_uc.execute(GetProjectInput(project_id=inp.project_id))
        project = result.project

        if inp.name is not None:
            project.name = inp.name
        if inp.lang is not None:
            project.lang = inp.lang
        if inp.meta is not None or inp.meta_unset:
            merged = {**project.meta, **(inp.meta or {})}
            project.meta = {k: v for k, v in merged.items() if k not in inp.meta_unset}
        if inp.authors is not None:
            # Team: каждому автору гарантируется валидный уникальный слаг
            # (новый автор из настроек приходит без него; слаг — ключ папки,
            # без него комплект нельзя довключить).
            if project.staffing == ProjectStaffing.team:
                # Слаг созданного проекта не выводится заново: клиент мог прислать автора без него.
                kept = keep_stored_slugs(inp.authors, project.authors)
                project.authors = normalize_team_authors(kept, project.lang.value)
            else:
                project.authors = inp.authors
        if inp.supervisor is not _MISSING:
            project.supervisor = inp.supervisor
        if inp.co_supervisor is not _MISSING:
            project.co_supervisor = inp.co_supervisor
        if inp.academic_supervisor is not _MISSING:
            project.academic_supervisor = inp.academic_supervisor
        if inp.pinned is not None:
            project.pinned = inp.pinned
        if inp.archived is not None:
            project.archived = inp.archived
        if inp.checks_override is not None:
            project.checks_override = inp.checks_override

        project.updated_at = datetime.now(tz=timezone.utc)
        self._project_repo.save(project)

        logger.info("project updated", project_id=str(inp.project_id))
        if self._auto_render is not None and _changes_rendered_data(inp):
            await asyncio.to_thread(self._auto_render.refresh_project, project)
        return UpdateProjectOutput(project=project)


def _changes_rendered_data(inp: UpdateProjectInput) -> bool:
    """Меняет ли правка данные, которые шаблон впечатывает в файлы (тема, язык, люди, мета)."""
    return (
        inp.name is not None
        or inp.lang is not None
        or inp.meta is not None
        or bool(inp.meta_unset)
        or inp.authors is not None
        or inp.supervisor is not _MISSING
        or inp.co_supervisor is not _MISSING
        or inp.academic_supervisor is not _MISSING
    )
