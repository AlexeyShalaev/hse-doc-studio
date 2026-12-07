"""Файлы авторендера в слиянии синхронизации: перерисовка презентации правкой не считается.

Презентации pptx и RevealJS Студия перерисовывает сама, пока студент их не правил
(use_cases.template_update.auto_render). Если Анна и Борис оба поменяли данные проекта, у каждого презентация
перерисована по-своему, и обычное слияние увидело бы правку с двух сторон: конфликт текста у RevealJS и «побеждает
новее» с копией проигравшего у pptx. Ни то ни другое не правка человека, поэтому решать тут нечего.

Сторона «нетронута», если её файл совпадает со свежим рендером по её же project.json. Это проверяется по коммитам,
без баз шаблона: база (`refs/hse/template/...`) у каждой Студии своя и по сети не ездит.

* нетронуты обе стороны: остаётся мой файл, а после слияния он перерисовывается по слитым данным;
* нетронута только моя: берётся чужая правка (или чужое удаление);
* нетронута только чужая: остаётся моя правка (или моё удаление);
* правили обе: обычное слияние, как у любого файла.

Перерисовка по слитым данным входит в коммит слияния, поэтому рабочая папка после синхронизации чистая, а у коллеги
после перемотки файл и данные уже сходятся. Файл перерисовывается, только если итог слияния совпадает с рендером
одной из сторон: правку человека слияние не трогает.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path

from hse_doc_studio.core.git_sync.merge.entities import ContentKind, MergeAction, MergeOp, MergePlan
from hse_doc_studio.core.git_sync.merge.planner import plan_fingerprint
from hse_doc_studio.core.git_sync.protocols import IGitRepoReader
from hse_doc_studio.core.git_sync.remote_project import PROJECT_FILE
from hse_doc_studio.core.template_update.entities import FileWrite, FileWriteKind
from hse_doc_studio.core.template_update.text import is_binary, restore_text_style, same_content
from hse_doc_studio.use_cases.template_update.auto_render import AutoRenderService

# Действия, где файл правили обе стороны: только в них перерисовка может выглядеть правкой.
_BOTH_CHANGED = (MergeAction.conflict, MergeAction.binary_newest, MergeAction.merged)


class RenderedSources:
    def __init__(self, auto_render: AutoRenderService, reader: IGitRepoReader) -> None:
        self._auto = auto_render
        self._reader = reader

    def renders_at(self, folder: Path, commit: str) -> dict[str, bytes]:
        """Свежий рендер файлов авторендера по project.json коммита."""
        raw = self._reader.read_files(folder, commit, [PROJECT_FILE]).get(PROJECT_FILE)
        return self._auto.renders_for(folder, raw)

    def adopt(self, folder: Path) -> None:
        """После применения: база шаблона помнит пришедший рендер (файлы не пишутся)."""
        self._auto.adopt(folder)

    def settle(self, folder: Path, plan: MergePlan, ours: str, theirs: str) -> MergePlan:
        """План, в котором перерисовка одной из сторон не спорит с другой стороной."""
        if not any(op.action in _BOTH_CHANGED and op.kind is not ContentKind.json for op in plan.ops):
            return plan
        mine, other = self.renders_at(folder, ours), self.renders_at(folder, theirs)
        if not mine and not other:
            return plan
        ops: list[MergeOp] = []
        for op in plan.ops:
            settled = _settled(op, mine, other)
            if settled is not None:
                ops.append(settled)
        if len(ops) == len(plan.ops) and all(a is b for a, b in zip(ops, plan.ops, strict=True)):
            return plan
        fingerprint = plan_fingerprint(ops, base_commit=plan.base_commit, theirs_commit=plan.theirs_commit)
        return replace(plan, ops=tuple(ops), fingerprint=fingerprint)

    def rerender(self, folder: Path, ours: str, theirs: str, writes: Sequence[FileWrite]) -> list[FileWrite]:
        """Записи слияния плюс перерисовка нетронутых файлов по слитым данным проекта."""
        fresh = self._auto.renders_for(folder, self._merged_project(folder, ours, writes))
        if not fresh:
            return list(writes)
        by_path = {w.path: w for w in writes}
        kept = [path for path in fresh if path not in by_path]
        current = self._reader.read_files(folder, ours, kept) if kept else {}
        finals = {path: by_path[path].content if path in by_path else current.get(path) for path in fresh}
        sides: tuple[dict[str, bytes], dict[str, bytes]] | None = None
        redrawn: dict[str, FileWrite] = {}
        for path, final in finals.items():
            if final is None or same_content(path, final, fresh[path]):
                continue
            if sides is None:
                sides = self.renders_at(folder, ours), self.renders_at(folder, theirs)
            if not any(same_content(path, final, side.get(path)) for side in sides):
                continue  # итог слияния правил человек
            content = fresh[path] if is_binary(path, fresh[path]) else restore_text_style(fresh[path], final)
            redrawn[path] = FileWrite(path, FileWriteKind.write, content)
        if not redrawn:
            return list(writes)
        return [w for w in writes if w.path not in redrawn] + list(redrawn.values())

    def _merged_project(self, folder: Path, ours: str, writes: Sequence[FileWrite]) -> bytes | None:
        """project.json итога слияния: из записей слияния или, если его слияние не меняет, мой."""
        written = [w for w in writes if w.path == PROJECT_FILE]
        if written:
            return written[-1].content if written[-1].kind is FileWriteKind.write else None
        return self._reader.read_files(folder, ours, [PROJECT_FILE]).get(PROJECT_FILE)


def _settled(op: MergeOp, mine: Mapping[str, bytes], other: Mapping[str, bytes]) -> MergeOp | None:
    """Решение по пути с учётом перерисовки; None: остаётся мой файл, решать нечего."""
    if op.action not in _BOTH_CHANGED or (op.path not in mine and op.path not in other):
        return op
    ours_rendered = op.ours is not None and same_content(op.path, op.ours, mine.get(op.path))
    theirs_rendered = op.theirs is not None and same_content(op.path, op.theirs, other.get(op.path))
    if ours_rendered and theirs_rendered:
        return None
    if op.action is MergeAction.merged:
        # Текст слился сам: правка человека с одной стороны и перерисовка с другой уже соединены.
        return op
    if theirs_rendered:
        return None
    if ours_rendered:
        action = MergeAction.delete if op.theirs is None else MergeAction.take_theirs
        return replace(
            op,
            action=action,
            conflict_type=None,
            merged=None,
            text=None,
            winner=None,
            copy_path=None,
            copy_content=None,
        )
    return op
