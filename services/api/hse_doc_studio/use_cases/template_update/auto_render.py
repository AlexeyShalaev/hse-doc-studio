"""Авторендер: Студия перерисовывает презентации, пока студент их не правил.

Презентации pptx и RevealJS (варианты документа с `engine: none`) шаблон заполняет данными проекта при создании, как
обычные исходники. В отличие от LaTeX-документов, они не читают `common/meta.tex`, который перегенерируется перед
каждой сборкой, поэтому после смены темы, руководителя или группы в настройках оставались со старыми данными.

Отпечаток последнего авторендера уже есть: это база обновления шаблона (`refs/hse/template/<версия>` в скрытом git,
infra.vcs.template_base_store), чистый рендер версии для проекта. Правило по каждому файлу:

* файл на диске совпадает со свежим рендером: писать нечего; если база помнит другое (рендер пришёл с другой
  реплики через синхронизацию), база догоняет файл;
* файл совпадает с базой, а свежий рендер другой: студент файл не трогал, Студия пишет свежий рендер и двигает
  базу на него, чтобы обновление шаблона по-прежнему видело файл нетронутым;
* иначе файл правил студент (или его нет): Студия его не трогает.

Сравнение по смыслу (core.template_update.text): концы строк, BOM и упаковка zip правкой не считаются. Не трогаются
файлы, снятые с отслеживания шаблона, и документы с зафиксированной для подписи версией. Пока идёт обновление
шаблона или синхронизация (есть журнал), авторендер ждёт. Коммитов истории авторендер не делает: перерисованный
файл попадает в историю ближайшим обычным коммитом (успешная сборка, правка), а без изменений файл не пишется.

В командной синхронизации перерисовка правкой не считается (use_cases.git_sync.rendered_sources): слияние
сравнивает каждую сторону со свежим рендером по её же данным, а после применения база догоняет пришедший рендер.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import structlog

from hse_doc_studio.core.catalog import TemplateVersion
from hse_doc_studio.core.entities import Document, Project
from hse_doc_studio.core.repositories import ISignatureRepository, ITemplateRepository
from hse_doc_studio.core.team import doc_base_dir
from hse_doc_studio.core.template_update.entities import AutoRenderedFile
from hse_doc_studio.core.template_update.protocols import (
    IAutoFileRenderer,
    ITemplateBaseStore,
    ITemplateTrackingRepository,
    IUpdateJournalRepository,
)
from hse_doc_studio.core.template_update.text import is_binary, restore_text_style, same_content
from hse_doc_studio.core.vcs.protocols import IVcsService

logger = structlog.get_logger()

_PROJECT_FILE = ".hse-studio/project.json"


def _write_atomic(target: Path, content: bytes) -> None:
    """Запись целиком через временный файл рядом: читатель (сверка совместной правки, сборка) не видит половины.

    Суффикс временного файла исключён из истории (`*.hse-update.tmp`): после сбоя он не попадёт в коммит.
    """
    fd, tmp = tempfile.mkstemp(prefix=".auto-render-", suffix=".hse-update.tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class AutoRenderService:
    def __init__(  # noqa: PLR0913 — шаблоны, рендер, база, отслеживание, журнал, история, подписи
        self,
        template_repo: ITemplateRepository,
        renderer: IAutoFileRenderer,
        base_store: ITemplateBaseStore,
        tracking_repo: ITemplateTrackingRepository,
        journal_repo: IUpdateJournalRepository,
        vcs_service: IVcsService,
        signature_repo: ISignatureRepository | None = None,
    ) -> None:
        self._template_repo = template_repo
        self._renderer = renderer
        self._store = base_store
        self._tracking = tracking_repo
        self._journals = journal_repo
        self._vcs = vcs_service
        self._signatures = signature_repo

    def refresh_project(self, project: Project) -> list[str]:
        """Перерисовать нетронутые файлы во всех базах проекта (после смены данных проекта)."""
        lock = project.lock
        version = self._template_repo.get_version(lock.pack_id, lock.template_id, lock.version)
        if version is None:
            return []
        return self.refresh(project, version)

    def refresh(self, project: Project, version: TemplateVersion, *, doc: Document | None = None) -> list[str]:
        """Перерисовать нетронутые файлы (только документа `doc`, если он задан); пути записанных файлов.

        Сбой авторендера не мешает операции, которая его вызвала: он пишется в журнал, файлы остаются как были.
        """
        try:
            return self._refresh(project, version, doc)
        except Exception as exc:  # noqa: BLE001 — авторендер вторичен для сборки и сохранения настроек
            logger.warning("auto render failed", project_id=str(project.id), exc=str(exc))
            return []

    def renders_for(self, folder: Path, project_json: bytes | None) -> dict[str, bytes]:
        """Свежий рендер файлов авторендера по данным `project_json` (содержимое project.json, например из коммита).

        Путь → содержимое, без снятых с отслеживания путей и зафиксированных для подписи документов. Пусто, если
        данные не разобрать или версии шаблона нет: тогда эти файлы считаются обычными.
        """
        if project_json is None:
            return {}
        try:
            project = self._renderer.read_project(project_json, folder)
            if project is None:
                return {}
            lock = project.lock
            version = self._template_repo.get_version(lock.pack_id, lock.template_id, lock.version)
            if version is None:
                return {}
            return {f.path: f.content for f in self._candidates(project, self._render(project, version, None))}
        except Exception as exc:  # noqa: BLE001 — без рендера файл просто сливается как обычный
            logger.warning("auto render for data failed", folder=str(folder), exc=str(exc))
            return {}

    def adopt(self, folder: Path) -> None:
        """База догоняет файлы, которые уже совпадают со свежим рендером (после синхронизации); файлы не пишутся.

        Перерисовку коллеги синхронизация приносит готовой: без этого база помнила бы прежний рендер, и следующая
        смена данных сочла бы файл правкой студента.
        """
        try:
            project = self._renderer.read_project((folder / _PROJECT_FILE).read_bytes(), folder)
            if project is None:
                return
            lock = project.lock
            version = self._template_repo.get_version(lock.pack_id, lock.template_id, lock.version)
            if version is not None:
                self._refresh(project, version, None, write=False)
        except Exception as exc:  # noqa: BLE001 — догон базы вторичен для синхронизации
            logger.warning("auto render adopt failed", folder=str(folder), exc=str(exc))

    def _base_commit(self, project: Project, version: TemplateVersion, doc: Document | None) -> str | None:
        """Коммит базы, если авторендеру сейчас можно работать; None: нельзя или незачем."""
        if doc is not None and doc.custom_file is not None:
            return None
        if not self._vcs.is_initialized(project) or self._journals.get(project.folder) is not None:
            return None
        # Без базы не отличить нетронутый файл от правленого: тогда ничего не трогаем.
        return self._store.base_commit(project, version.version)

    def _refresh(  # noqa: C901
        self, project: Project, version: TemplateVersion, doc: Document | None, *, write: bool = True
    ) -> list[str]:
        base_commit = self._base_commit(project, version, doc)
        if base_commit is None:
            return []
        candidates = self._candidates(project, self._render(project, version, doc))
        if not candidates:
            return []
        base_files = self._store.files_at(project, base_commit, [f.path for f in candidates])
        written: list[str] = []
        base_updates: dict[str, bytes] = {}
        for item in candidates:
            step = _apply_one(project.folder / item.path, item, base_files.get(item.path), write=write)
            if step is None:
                continue
            new_base, wrote = step
            base_updates[item.path] = new_base
            if wrote:
                written.append(item.path)
        # Сначала файлы, потом база: если база не сдвинется, следующий проход догонит её по совпадению со свежим
        # рендером. Наоборот было бы хуже: база впереди файла выглядела бы правкой студента навсегда.
        if base_updates:
            self._store.update_files(
                project,
                version.version,
                base_updates,
                expected=base_commit,
                message=f"Авторендер: {version.pack_id}/{version.template_id}@{version.version}",
            )
        if written:
            logger.info("auto render refreshed files", project_id=str(project.id), files=written)
        return written

    def _render(self, project: Project, version: TemplateVersion, doc: Document | None) -> list[AutoRenderedFile]:
        if doc is None:
            return self._renderer.render(project, version)
        return self._renderer.render(project, version, def_id=doc.def_id, base_dir=doc_base_dir(project, doc))

    def _candidates(self, project: Project, fresh: list[AutoRenderedFile]) -> list[AutoRenderedFile]:
        """Свежие рендеры без снятых с отслеживания путей и без документов, зафиксированных для подписи."""
        if not fresh:
            return []
        ignored = self._tracking.get(project.folder).ignored
        held: set[str] = set()
        if self._signatures is not None:
            state = self._signatures.get_state(project.folder)
            held_ids = set(state.frozen) | set(state.detached)
            held = {f"{d.def_id}\0{doc_base_dir(project, d)}" for d in project.documents if d.id in held_ids}
        return [f for f in fresh if f.path not in ignored and f"{f.def_id}\0{f.base_dir}" not in held]


def _apply_one(target: Path, item: AutoRenderedFile, base: bytes | None, *, write: bool) -> tuple[bytes, bool] | None:
    """Решение по одному файлу: (новое содержимое базы, записан ли файл) или None, если база и файл остаются.

    Без `write` остаётся только догон базы: файл, уже совпадающий со свежим рендером.
    """
    try:
        ours = target.read_bytes()
    except OSError:
        # Файла нет: студент его удалил или не довключал, возвращать не наше дело.
        return None
    if same_content(item.path, ours, item.content):
        # Файл уже совпадает со свежим рендером; база догоняет его, если помнит другое.
        if base is None or not same_content(item.path, base, ours):
            return ours, False
        return None
    if not write or base is None or not same_content(item.path, ours, base):
        return None  # файл правил студент (или писать сейчас нельзя)
    content = item.content if is_binary(item.path, item.content) else restore_text_style(item.content, ours)
    _write_atomic(target, content)
    return content, True
