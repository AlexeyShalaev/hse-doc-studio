"""КП СПИ 2026.2.1: какую тему печатают титульные документы.

Правило: name_ru или name_en по языку работы, иначе тема автора в группе, иначе название проекта. Короткая подпись в
шапке слайдов остаётся названием проекта (в группе темой автора). Файлы создаются тем же кодом, что и в Студии:
сценарии Студии паков содержимое файлов не видят.
"""

from __future__ import annotations

import re
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree as ET

import pytest
from hse_doc_studio.core.catalog import TemplateVersion
from hse_doc_studio.core.entities import Project
from hse_doc_studio.core.enums import EngineType, Lang, ProjectKind, ProjectStaffing
from hse_doc_studio.core.team import project_bases
from hse_doc_studio.core.value_objects import Author, ProjectLock
from hse_doc_studio.infra.forms.form_renderer import FormOutputRenderer
from hse_doc_studio.infra.project_init.template_renderer import (
    TemplateRenderer,
    instantiate_base,
    regenerate_dynamic_includes,
)
from hse_doc_studio.infra.template.yaml_template_repository import YamlTemplateRepository
from hse_doc_studio.use_cases.forms.render_form import _build_context

_PACKS = Path(__file__).resolve().parents[6] / "packs"
_VERSION = "2026.2.1"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"

_NAME = "КП Иванов"
_RU = "Контур согласования действий LLM-агента"
_EN = "An Approval Gate for LLM Agents"
_OWN = "Тема из карточки автора"


@pytest.fixture(scope="module")
def repo() -> YamlTemplateRepository:
    return YamlTemplateRepository(_PACKS)


def _create(
    repo: YamlTemplateRepository,
    folder: Path,
    lang: Lang,
    meta: dict[str, str],
    *,
    team: bool = False,
    topic: str | None = None,
) -> Project:
    """Проект версии 2026.2.1 на диске."""
    version: TemplateVersion | None = repo.get_version("hse-cs-sse", "coursework", _VERSION)
    assert version is not None
    authors = [Author(name="Иванов И.И.", group="МСПИН261", slug="ivanov" if team else None, topic=topic)]
    if team:
        authors.append(Author(name="Петров П.П.", slug="petrov"))
    moment = datetime(2026, 11, 29, tzinfo=UTC)
    project = Project(
        id=uuid4(),
        name=_NAME,
        folder=folder,
        lock=ProjectLock(pack_id="hse-cs-sse", template_id="coursework", version=_VERSION, engine=EngineType.xelatex),
        kind=ProjectKind.project,
        staffing=ProjectStaffing.team if team else ProjectStaffing.solo,
        lang=lang,
        authors=authors,
        meta={"year": "2027", **meta},
        supervisor=None,
        co_supervisor=None,
        documents=[],
        created_at=moment,
        updated_at=moment,
    )
    for base_dir, author in project_bases(project):
        instantiate_base(project, version, repo, TemplateRenderer(), base_dir, author)
    regenerate_dynamic_includes(project, version, repo)
    return project


def _base(project: Project) -> Path:
    """Комплект первого автора: в группе его папка."""
    return project.folder / "ivanov" if project.authors[0].slug else project.folder


def _link_file(project: Project) -> str:
    """Файл со ссылкой на репозиторий: выход анкеты, собирается из настроек тем же кодом, что и в Студии."""
    source = _PACKS / "hse-cs-sse/templates/coursework/versions" / _VERSION / "files/code-link/link.txt"
    context = _build_context(project, {}, project.authors[0])
    return FormOutputRenderer().render(source.read_text(encoding="utf-8"), context)


def _slide(base: Path, number: int) -> ET.Element:
    with zipfile.ZipFile(base / "presentation/pptx/presentation.pptx") as archive:
        return ET.fromstring(archive.read(f"ppt/slides/slide{number}.xml"))


def _lines(slide: ET.Element, shape_name: str) -> list[str]:
    """Непустые строки фигуры: абзацы, а внутри абзаца разрывы `a:br`."""
    for shape in slide.iter(f"{_P}sp"):
        properties = shape.find(f"{_P}nvSpPr/{_P}cNvPr")
        if properties is None or properties.get("name") != shape_name:
            continue
        lines: list[str] = []
        for paragraph in shape.iter(f"{_A}p"):
            current = ""
            for child in paragraph:
                if child.tag == f"{_A}br":
                    lines.append(current)
                    current = ""
                else:
                    current += "".join(t.text or "" for t in child.iter(f"{_A}t"))
            lines.append(current)
        return [line for line in lines if line]
    raise AssertionError(f"нет фигуры {shape_name!r}")


def _title_sizes(slide: ET.Element) -> list[int]:
    shape = next(s for s in slide.iter(f"{_P}sp") if s.find(f".//{_P}ph[@type='title']") is not None)
    return [int(r.find(f"{_A}rPr").get("sz", "0")) for r in shape.iter(f"{_A}r")]  # type: ignore[union-attr]


def _macro(base: Path, name: str) -> str:
    rendered = (base / "common/meta.tex").read_text(encoding="utf-8")
    match = re.search(r"\\newcommand\{\\" + name + r"\}\{%\n(.*)\}", rendered)
    assert match is not None, name
    return match.group(1)


def _reveal(base: Path) -> tuple[str, str]:
    """Тема на титульном и на последнем слайде RevealJS."""
    html = (base / "presentation/reveal/index.html").read_text(encoding="utf-8")
    title = re.search(r'<div class="topic(?: long)?">(.*?)</div>', html)
    assert title is not None
    final = html[html.rindex("<section") :]
    return title.group(1), final


@pytest.mark.parametrize(
    ("lang", "meta", "team", "topic", "expected", "second", "short"),
    [
        (Lang.ru, {"name_ru": _RU, "name_en": _EN}, False, None, _RU, _EN, _NAME),
        (Lang.en, {"name_ru": _RU, "name_en": _EN}, False, None, _EN, _RU, _NAME),
        (Lang.ru, {}, False, None, _NAME, None, _NAME),
        (Lang.en, {}, False, None, _NAME, None, _NAME),
        (Lang.ru, {"name_en": _EN}, False, None, _NAME, _EN, _NAME),
        (Lang.en, {"name_ru": _RU}, False, None, _NAME, _RU, _NAME),
        (Lang.ru, {"name_ru": _RU, "name_en": _RU}, False, None, _RU, None, _NAME),
        (Lang.ru, {}, True, _OWN, _OWN, None, _OWN),
        (Lang.en, {}, True, _OWN, _OWN, None, _OWN),
        (Lang.ru, {"name_ru": _RU}, True, _OWN, _RU, None, _OWN),
    ],
)
def test__titles__print_topic_of_the_work(  # noqa: PLR0913
    repo: YamlTemplateRepository,
    tmp_path: Path,
    lang: Lang,
    meta: dict[str, str],
    team: bool,
    topic: str | None,
    expected: str,
    second: str | None,
    short: str,
) -> None:
    project = _create(repo, tmp_path, lang, meta, team=team, topic=topic)
    base = _base(project)

    # PowerPoint: титульный слайд, последний слайд и короткая подпись в шапке.
    assert _lines(_slide(base, 1), "Заголовок 1") == [expected, *([second] if second else [])]
    assert _lines(_slide(base, 20), "Текст 3") == ["Иванов И.И.,", expected]
    assert _lines(_slide(base, 20), "Текст 5") == [short]
    # RevealJS.
    reveal_title, reveal_final = _reveal(base)
    assert reveal_title == expected
    assert expected in reveal_final
    # LaTeX: отчёт и Beamer берут тему из meta.tex.
    assert _macro(base, "hseTopic") == expected
    assert r"\hseTopic" in (base / "report/title.tex").read_text(encoding="utf-8")
    assert (base / "presentation/beamer/presentation.tex").read_text(encoding="utf-8").count(r"\hseTopic") >= 2
    # Файл со ссылкой на репозиторий: обе темы там свои, строка идёт на языке работы.
    link = _link_file(project)
    assert f"{'Topic' if lang is Lang.en else 'Тема'}: {expected}\n" in link


def test__titles__solo_ignores_topic_from_author_card(repo: YamlTemplateRepository, tmp_path: Path) -> None:
    base = _base(_create(repo, tmp_path, Lang.ru, {}, topic=_OWN))

    assert _lines(_slide(base, 1), "Заголовок 1") == [_NAME]
    assert _lines(_slide(base, 20), "Текст 3") == ["Иванов И.И.,", _NAME]
    assert _reveal(base)[0] == _NAME
    assert _macro(base, "hseTopic") == _NAME


@pytest.mark.parametrize("lang", [Lang.ru, Lang.en])
def test__pptx__filled_and_title_slide_without_hint_boxes(
    repo: YamlTemplateRepository, tmp_path: Path, lang: Lang
) -> None:
    base = _base(_create(repo, tmp_path, lang, {"name_ru": "Тема <1> & «2»", "name_en": "Topic <1> & 2"}))

    with zipfile.ZipFile(base / "presentation/pptx/presentation.pptx") as archive:
        slides = [n for n in archive.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
        texts = {n: archive.read(n).decode("utf-8") for n in slides}
    assert len(texts) == 20
    for name, text in texts.items():
        ET.fromstring(text.encode("utf-8"))
        assert not [marker for marker in ("‹", "{{", "((*") if marker in text], name
    title = _slide(base, 1)
    assert _lines(title, "Заголовок 1")[0] == ("Тема <1> & «2»" if lang is Lang.ru else "Topic <1> & 2")
    assert not [g for g in title.iter(f"{_A}prstGeom") if "Callout" in g.get("prst", "")]
    # Соруководителя нет: и строки нет.
    shown = " ".join(t.text or "" for t in title.iter(f"{_A}t"))
    assert "оруководител" not in shown
    assert "Co-supervisor" not in shown
    assert "Иванов И.И." in shown
    assert "МСПИН261" in shown
    assert ("Москва 2027" if lang is Lang.ru else "Moscow 2027") in shown


def test__pptx_en__hint_boxes_are_in_english(repo: YamlTemplateRepository, tmp_path: Path) -> None:
    base = _base(_create(repo, tmp_path, Lang.en, {}))

    checked = 0
    for number in range(1, 21):
        for shape in _slide(base, number).iter(f"{_P}sp"):
            geometry = shape.find(f".//{_A}prstGeom")
            if geometry is None or "Callout" not in geometry.get("prst", ""):
                continue
            checked += 1
            hint = "".join(t.text or "" for t in shape.iter(f"{_A}t"))
            assert not re.search("[а-яё]", hint, re.IGNORECASE), (number, hint)
    assert checked == 19


@pytest.mark.parametrize(
    ("length", "title", "other", "final"),
    [(30, 2400, 2400, 2000), (100, 2000, 1600, 1600), (200, 1600, 1400, 1400)],
)
def test__pptx__long_topic_is_set_smaller(  # noqa: PLR0913
    repo: YamlTemplateRepository, tmp_path: Path, length: int, title: int, other: int, final: int
) -> None:
    base = _base(_create(repo, tmp_path, Lang.ru, {"name_ru": "т" * length, "name_en": "t" * length}))

    assert _title_sizes(_slide(base, 1)) == [title, other]
    sizes = [int(p.get("sz", "0")) for p in _slide(base, 20).iter(f"{_A}rPr")]
    assert final in sizes
