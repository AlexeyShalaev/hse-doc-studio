"""Перерисовка презентаций авторендером в слиянии синхронизации: правкой она не считается."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest
from hse_doc_studio.core.git_sync.merge.entities import ConflictType, ContentKind, MergeAction, MergeOp, MergePlan
from hse_doc_studio.core.git_sync.merge.planner import plan_fingerprint
from hse_doc_studio.core.git_sync.remote_project import PROJECT_FILE
from hse_doc_studio.core.template_update.entities import FileWrite, FileWriteKind
from hse_doc_studio.use_cases.git_sync.rendered_sources import RenderedSources

pytestmark = pytest.mark.unit

_FOLDER = Path("/projects/p")
_OURS, _THEIRS = "a" * 40, "c" * 40
_SLIDES = "presentation/reveal/index.html"
_PPTX = "presentation/pptx/presentation.pptx"
_NOTE = "notes/a.txt"
# Данные проекта сторон и слитые данные; «рендер» это просто текст с данными.
_JSON = {_OURS: b"ours-data", _THEIRS: b"theirs-data"}


def _render(data: bytes) -> dict[str, bytes]:
    return {_SLIDES: b"<h1>" + data + b"</h1>\n", _PPTX: b"PK" + data}


class _Auto:
    def renders_for(self, _folder: Path, project_json: bytes | None) -> dict[str, bytes]:
        return _render(project_json) if project_json is not None else {}


class _Reader:
    def __init__(self, ours_files: Mapping[str, bytes] | None = None) -> None:
        self.ours_files = dict(ours_files or {})

    def read_files(self, _folder: Path, commit: str, paths: Sequence[str]) -> Mapping[str, bytes | None]:
        tree = {PROJECT_FILE: _JSON[commit], **(self.ours_files if commit == _OURS else {})}
        return {path: tree.get(path) for path in paths}


def _sources(ours_files: Mapping[str, bytes] | None = None) -> RenderedSources:
    return RenderedSources(_Auto(), _Reader(ours_files))  # type: ignore[arg-type]


def _plan(*ops: MergeOp) -> MergePlan:
    return MergePlan("b" * 40, _THEIRS, ops, plan_fingerprint(ops, base_commit="b" * 40, theirs_commit=_THEIRS))


def _conflict(path: str, ours: bytes | None, theirs: bytes | None) -> MergeOp:
    kind = ContentKind.binary if path.endswith(".pptx") else ContentKind.text
    conflict = ConflictType.content if ours is not None and theirs is not None else ConflictType.deleted_by_them
    return MergeOp(path, kind, MergeAction.conflict, conflict, base=b"old", ours=ours, theirs=theirs, merged=ours)


_MINE = _render(b"ours-data")
_OTHER = _render(b"theirs-data")


def test__both_sides_only_redrawn__no_decision_is_left() -> None:
    newest = MergeOp(
        _PPTX,
        ContentKind.binary,
        MergeAction.binary_newest,
        ours=_MINE[_PPTX],
        theirs=_OTHER[_PPTX],
        copy_path="presentation/pptx/presentation.conflict-1234567.pptx",
    )
    plan = _plan(_conflict(_SLIDES, _MINE[_SLIDES], _OTHER[_SLIDES]), newest)

    settled = _sources().settle(_FOLDER, plan, _OURS, _THEIRS)

    assert settled.ops == ()
    assert settled.is_clean
    assert settled.fingerprint != plan.fingerprint


def test__my_redraw_against_their_edit__their_edit_is_taken() -> None:
    plan = _plan(_conflict(_SLIDES, _MINE[_SLIDES], b"<h1>hand made</h1>\n"), _conflict(_PPTX, _MINE[_PPTX], None))

    settled = _sources().settle(_FOLDER, plan, _OURS, _THEIRS)

    assert [(op.path, op.action, op.conflict_type) for op in settled.ops] == [
        (_SLIDES, MergeAction.take_theirs, None),
        (_PPTX, MergeAction.delete, None),
    ]


def test__their_redraw_against_my_edit__my_edit_stays() -> None:
    plan = _plan(_conflict(_SLIDES, b"<h1>mine by hand</h1>\n", _OTHER[_SLIDES]))

    assert _sources().settle(_FOLDER, plan, _OURS, _THEIRS).ops == ()


def test__edits_on_both_sides_and_other_files__stay_as_planned() -> None:
    edited = _conflict(_SLIDES, b"<h1>mine</h1>\n", b"<h1>theirs</h1>\n")
    note = _conflict(_NOTE, b"x\n", b"y\n")
    merged = MergeOp(
        _SLIDES, ContentKind.text, MergeAction.merged, ours=_MINE[_SLIDES], theirs=b"edit\n", merged=b"both\n"
    )
    plan = _plan(edited, note)

    assert _sources().settle(_FOLDER, plan, _OURS, _THEIRS) is plan
    # Текст, слитый сам из перерисовки и правки, остаётся слитым.
    assert _sources().settle(_FOLDER, _plan(merged), _OURS, _THEIRS).ops == (merged,)


def test__rerender__redraws_untouched_results_with_the_merged_data() -> None:
    sources = _sources({_SLIDES: _MINE[_SLIDES], _PPTX: _MINE[_PPTX]})
    writes = [FileWrite(PROJECT_FILE, FileWriteKind.write, b"merged-data"), FileWrite(_NOTE, FileWriteKind.write, b"n")]

    result = {w.path: w.content for w in sources.rerender(_FOLDER, _OURS, _THEIRS, writes)}

    assert result == {PROJECT_FILE: b"merged-data", _NOTE: b"n", **_render(b"merged-data")}


def test__rerender__leaves_hand_edits_and_taken_edits_alone() -> None:
    sources = _sources({_SLIDES: b"<h1>mine by hand</h1>\n", _PPTX: _MINE[_PPTX]})
    taken = FileWrite(_PPTX, FileWriteKind.write, b"PK their own deck")
    writes = [FileWrite(PROJECT_FILE, FileWriteKind.write, b"merged-data"), taken]

    assert sources.rerender(_FOLDER, _OURS, _THEIRS, writes) == writes
