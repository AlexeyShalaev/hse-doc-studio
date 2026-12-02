"""ПИ: тема на титулах и слайдах в курсовом проекте 2026.3.1 и ВКР 2026.2.1.

Правило: работа на английском печатает название из поля name_en (пусто: тема автора в группе, иначе название проекта),
работа на русском печатает тему автора в группе, иначе название проекта. Короткая подпись в шапке слайдов остаётся
названием проекта. Файлы создаются тем же кодом, что и в Студии: сценарии Студии паков содержимое файлов не видят.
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
_VERSIONS = {"coursework": "2026.3.1", "vkr": "2026.2.1"}
_TEMPLATES = list(_VERSIONS)
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"

_NAME = "Ядро облачной платформы"
_EN = "The Core of the Cloud Platform"
_OWN = "Серверная часть платформы"


@pytest.fixture(scope="module")
def repo() -> YamlTemplateRepository:
    return YamlTemplateRepository(_PACKS)


def _create(  # noqa: PLR0913
    repo: YamlTemplateRepository,
    folder: Path,
    template: str,
    lang: Lang,
    meta: dict[str, str],
    *,
    team: bool = False,
    topic: str | None = None,
) -> Project:
    """Проект новой версии на диске."""
    version: TemplateVersion | None = repo.get_version("hse-cs-se", template, _VERSIONS[template])
    assert version is not None
    authors = [Author(name="Иванов И.И.", group="БПИ261", slug="ivanov" if team else None, topic=topic)]
    if team:
        authors.append(Author(name="Петров П.П.", slug="petrov"))
    moment = datetime(2026, 12, 2, tzinfo=UTC)
    project = Project(
        id=uuid4(),
        name=_NAME,
        folder=folder,
        lock=ProjectLock(
            pack_id="hse-cs-se", template_id=template, version=_VERSIONS[template], engine=EngineType.xelatex
        ),
        kind=ProjectKind.research,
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
    """Файл со ссылкой на код: выход анкеты, собирается из настроек тем же кодом, что и в Студии."""
    template = project.lock.template_id
    source = _PACKS / "hse-cs-se/templates" / template / "versions" / _VERSIONS[template] / "files/code-link/link.txt"
    context = _build_context(project, {}, project.authors[0])
    return FormOutputRenderer().render(source.read_text(encoding="utf-8"), context)


def _pptx(base: Path) -> zipfile.ZipFile:
    return zipfile.ZipFile(base / "presentation/pptx/presentation.pptx")


def _slide(base: Path, number: int) -> ET.Element:
    with _pptx(base) as archive:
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


def _flag(base: Path, name: str) -> bool:
    rendered = (base / "common/meta.tex").read_text(encoding="utf-8")
    match = re.search(r"\\" + name + r"(true|false)", rendered)
    assert match is not None, name
    return match.group(1) == "true"


def _reveal(base: Path) -> tuple[str, str, str | None]:
    """Тема на титульном и на последнем слайде RevealJS и вторая строка титульного слайда."""
    html = (base / "presentation/reveal/index.html").read_text(encoding="utf-8")
    title = re.search(r'<div class="topic(?: long)?">(.*?)</div>', html)
    assert title is not None
    other = re.search(r'<div class="topic-en">(.*?)</div>', html)
    return title.group(1), html[html.rindex("<section") :], other.group(1) if other else None


_CASES = [
    # (язык, meta, команда, тема автора, тема на титуле, вторая строка, короткая подпись)
    (Lang.ru, {"name_en": _EN}, False, None, _NAME, _EN, _NAME),
    (Lang.en, {"name_en": _EN}, False, None, _EN, _NAME, _NAME),
    (Lang.ru, {}, False, None, _NAME, None, _NAME),
    (Lang.en, {}, False, None, _NAME, None, _NAME),
    (Lang.en, {"name_en": _NAME}, False, None, _NAME, None, _NAME),
    (Lang.ru, {"name_en": _EN}, True, _OWN, _OWN, _EN, _OWN),
    (Lang.en, {"name_en": _EN}, True, _OWN, _EN, _OWN, _OWN),
    (Lang.en, {}, True, _OWN, _OWN, None, _OWN),
]


@pytest.mark.parametrize("template", _TEMPLATES)
@pytest.mark.parametrize(("lang", "meta", "team", "topic", "expected", "second", "short"), _CASES)
def test__titles__print_topic_of_the_work(  # noqa: PLR0913
    repo: YamlTemplateRepository,
    tmp_path: Path,
    template: str,
    lang: Lang,
    meta: dict[str, str],
    team: bool,
    topic: str | None,
    expected: str,
    second: str | None,
    short: str,
) -> None:
    project = _create(repo, tmp_path, template, lang, meta, team=team, topic=topic)
    base = _base(project)

    # PowerPoint: титульный слайд, последний слайд и короткая подпись в шапке.
    assert _lines(_slide(base, 1), "Заголовок 1") == [expected, *([second] if second else [])]
    assert _lines(_slide(base, 20), "Текст 3") == ["Иванов И.И.,", expected]
    assert _lines(_slide(base, 20), "Текст 5") == [short]
    # RevealJS.
    reveal_title, reveal_final, reveal_other = _reveal(base)
    assert reveal_title == expected
    assert reveal_other == second
    assert expected in reveal_final
    # LaTeX: титулы и Beamer берут тему из meta.tex.
    assert _macro(base, "hseTopic") == expected
    assert _flag(base, "hseSlideOtherTitle") is (second is not None)
    title_files = (
        ["report/title.tex", "interim_report/title.tex"] if template == "coursework" else ["interim_report/title.tex"]
    )
    for name in title_files:
        assert r"\hseTopic" in (base / name).read_text(encoding="utf-8"), name
    assert (base / "presentation/beamer/presentation.tex").read_text(encoding="utf-8").count(r"\hseTopic") >= 2
    # Файл со ссылкой на код: строка идёт на языке работы.
    link = _link_file(project)
    assert f"{'Topic' if lang is Lang.en else 'Тема'}: {expected}\n" in link


@pytest.mark.parametrize("template", _TEMPLATES)
@pytest.mark.parametrize("lang", [Lang.ru, Lang.en])
def test__pptx__filled_and_title_slide_without_hint_boxes(
    repo: YamlTemplateRepository, tmp_path: Path, template: str, lang: Lang
) -> None:
    base = _base(_create(repo, tmp_path, template, lang, {"name_en": "Topic <1> & 2"}))

    with _pptx(base) as archive:
        slides = [n for n in archive.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
        texts = {n: archive.read(n).decode("utf-8") for n in slides}
        names = archive.namelist()
        title_rels = archive.read("ppt/slides/_rels/slide1.xml.rels").decode("utf-8")
        notes_target = re.search(r'Target="\.\./notesSlides/(notesSlide\d+\.xml)"', title_rels)
        assert notes_target is not None
        notes = archive.read(f"ppt/notesSlides/{notes_target.group(1)}").decode("utf-8")
        content_types = archive.read("[Content_Types].xml").decode("utf-8")
    assert len(texts) == 20
    for name, text in texts.items():
        ET.fromstring(text.encode("utf-8"))
        assert not [marker for marker in ("‹", "{{", "((*") if marker in text], name
    title = _slide(base, 1)
    expected = "Topic <1> & 2" if lang is Lang.en else _NAME
    assert _lines(title, "Заголовок 1")[0] == expected
    # На титульном слайде нет рамок-подсказок и комментария: они в заметках докладчика.
    assert not [g for g in title.iter(f"{_A}prstGeom") if "Callout" in g.get("prst", "")]
    assert "comment" not in title_rels
    assert not [n for n in names if n.startswith("ppt/comments/")]
    assert "comments" not in content_types
    assert ("Hints for the title slide" if lang is Lang.en else "Подсказки к титульному слайду") in notes
    shown = " ".join(t.text or "" for t in title.iter(f"{_A}t"))
    assert "Иванов И.И." in shown
    assert "БПИ261" in shown
    assert ("Moscow 2027" if lang is Lang.en else "Москва 2027") in shown


@pytest.mark.parametrize("template", _TEMPLATES)
def test__pptx__long_topic_is_set_smaller(repo: YamlTemplateRepository, tmp_path: Path, template: str) -> None:
    short = _title_sizes(_slide(_base(_create(repo, tmp_path / "s", template, Lang.ru, {"name_en": "t" * 30})), 1))
    long = _title_sizes(_slide(_base(_create(repo, tmp_path / "l", template, Lang.ru, {"name_en": "t" * 150})), 1))

    assert short == [2400, 2400]
    assert long == [2000, 1600]
