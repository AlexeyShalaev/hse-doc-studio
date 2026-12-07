"""ПИ: поле «Тема на русском» (name_ru) в курсовом проекте 2026.4.0 и ВКР 2026.3.0.

Правило: работа на русском печатает name_ru, а пустое поле даёт прежнюю тему (тема автора в группе, иначе название
проекта). Работа на английском печатает name_en, а второй строкой на титульном слайде тему на русском: name_ru, если
заполнено, иначе, как раньше, название проекта при заполненном name_en. «Наименование программы» в документах ЕСПД
(\\hseProjectName) от name_ru не зависит. Выпущенные 2026.3.1 и 2026.2.1 проверяет test_se_titles_patch.py.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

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

from tests.unit.infra.project_init.test_se_titles_patch import _base, _flag, _lines, _macro, _reveal, _slide

_PACKS = Path(__file__).resolve().parents[6] / "packs"
_VERSIONS = {"coursework": "2026.4.0", "vkr": "2026.3.0"}
_TEMPLATES = list(_VERSIONS)

_NAME = "Ядро облачной платформы"
_RU = "Ядро облачной платформы для управления ИТ-инфраструктурой"
_EN = "The Core of the Cloud Platform"
_OWN = "Серверная часть платформы"
_OWN_RU = "Серверная часть облачной платформы для управления ИТ-инфраструктурой"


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
    author_meta: dict[str, Any] | None = None,
    kind: ProjectKind = ProjectKind.research,
) -> Project:
    """Проект новой версии на диске."""
    version: TemplateVersion | None = repo.get_version("hse-cs-se", template, _VERSIONS[template])
    assert version is not None
    authors = [
        Author(
            name="Иванов И.И.",
            group="БПИ261",
            slug="ivanov" if team else None,
            topic=topic,
            meta=dict(author_meta or {}),
        )
    ]
    if team:
        authors.append(Author(name="Петров П.П.", slug="petrov"))
    moment = datetime(2026, 12, 7, tzinfo=UTC)
    project = Project(
        id=uuid4(),
        name=_NAME,
        folder=folder,
        lock=ProjectLock(
            pack_id="hse-cs-se", template_id=template, version=_VERSIONS[template], engine=EngineType.xelatex
        ),
        kind=kind,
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


def _form_output(project: Project, relative: str) -> str:
    """Выход анкеты (ссылка на код, декларация ИИ) тем же кодом, что и в Студии."""
    lock = project.lock
    source = _PACKS / "hse-cs-se/templates" / lock.template_id / "versions" / lock.version / relative
    context = _build_context(project, {}, project.authors[0])
    return FormOutputRenderer().render(source.read_text(encoding="utf-8"), context)


@pytest.mark.parametrize("template", _TEMPLATES)
def test__name_ru__optional_author_field_next_to_name_en(repo: YamlTemplateRepository, template: str) -> None:
    version = repo.get_version("hse-cs-se", template, _VERSIONS[template])
    assert version is not None
    fields = version.meta_fields
    keys = list(fields)

    name_ru, name_en = fields["name_ru"], fields["name_en"]
    assert keys.index("name_ru") == keys.index("name_en") + 1
    assert (name_ru.group, name_ru.scope, name_ru.required_at) == (name_en.group, name_en.scope, "never")
    assert name_ru.label["ru"] == "Тема на русском (если проект называется не так, как тема)"
    assert name_ru.label["en"] == "Title in Russian"


_CASES = [
    # (язык, meta проекта, команда, тема автора, meta автора, тема на титуле, вторая строка, тема на русском)
    # Работа на русском: name_ru становится темой, name_en остаётся второй строкой.
    (Lang.ru, {"name_ru": _RU}, False, None, None, _RU, None, _RU),
    (Lang.ru, {"name_ru": _RU, "name_en": _EN}, False, None, None, _RU, _EN, _RU),
    # Пустое name_ru: как в 2026.3.1 / 2026.2.1.
    (Lang.ru, {}, False, None, None, _NAME, None, _NAME),
    (Lang.ru, {"name_en": _EN}, False, None, None, _NAME, _EN, _NAME),
    (Lang.en, {"name_en": _EN}, False, None, None, _EN, _NAME, _NAME),
    (Lang.en, {}, False, None, None, _NAME, None, _NAME),
    # Работа на английском: name_ru второй строкой, если заполнено и отличается от темы.
    (Lang.en, {"name_en": _EN, "name_ru": _RU}, False, None, None, _EN, _RU, _RU),
    (Lang.en, {"name_ru": _RU}, False, None, None, _NAME, _RU, _RU),
    (Lang.en, {"name_ru": _NAME}, False, None, None, _NAME, None, _NAME),
    # Команда: своя тема на русском у автора (scope: author), без неё тема автора, как раньше.
    (Lang.ru, {"name_ru": _RU}, True, _OWN, {"name_ru": _OWN_RU}, _OWN_RU, None, _OWN_RU),
    (Lang.ru, {}, True, _OWN, None, _OWN, None, _OWN),
    (Lang.en, {"name_en": _EN}, True, _OWN, {"name_ru": _OWN_RU}, _EN, _OWN_RU, _OWN_RU),
    (Lang.en, {"name_en": _EN}, True, _OWN, None, _EN, _OWN, _OWN),
]


@pytest.mark.parametrize("template", _TEMPLATES)
@pytest.mark.parametrize(("lang", "meta", "team", "topic", "author_meta", "expected", "second", "ru"), _CASES)
def test__name_ru__topic_by_language_of_the_work(  # noqa: PLR0913
    repo: YamlTemplateRepository,
    tmp_path: Path,
    template: str,
    lang: Lang,
    meta: dict[str, str],
    team: bool,
    topic: str | None,
    author_meta: dict[str, str] | None,
    expected: str,
    second: str | None,
    ru: str,
) -> None:
    project = _create(repo, tmp_path, template, lang, meta, team=team, topic=topic, author_meta=author_meta)
    base = _base(project)
    short = topic or _NAME

    # PowerPoint: титульный и последний слайды; короткая подпись в шапке остаётся названием проекта.
    assert _lines(_slide(base, 1), "Заголовок 1") == [expected, *([second] if second else [])]
    assert _lines(_slide(base, 20), "Текст 3") == ["Иванов И.И.,", expected]
    assert _lines(_slide(base, 20), "Текст 5") == [short]
    # RevealJS.
    reveal_title, reveal_final, reveal_other = _reveal(base)
    assert reveal_title == expected
    assert reveal_other == second
    assert expected in reveal_final
    # LaTeX: тема и вторая строка Beamer из meta.tex; «Наименование программы» ЕСПД не меняется.
    assert _macro(base, "hseTopic") == expected
    assert _macro(base, "hseTitleRu") == ru
    assert _macro(base, "hseProjectName") == short
    assert _flag(base, "hseSlideOtherTitle") is (second is not None)
    beamer = (base / "presentation/beamer/presentation.tex").read_text(encoding="utf-8")
    assert r"\textrussian{\hseProjectName}" not in beamer
    if lang is Lang.en:
        assert r"\textrussian{\hseTitleRu}" in beamer
    # Файл со ссылкой на код идёт на языке работы, декларация ИИ всегда на русском.
    link = _form_output(project, "files/code-link/link.txt")
    assert f"{'Topic' if lang is Lang.en else 'Тема'}: {expected}\n" in link
    declaration = _form_output(project, "files/ai-usage/form.md")
    assert re.search(r"\*\*Тема [^*]+:\*\* " + re.escape(ru) + "\n", declaration)


def test__name_ru__topic_presentation_of_the_thesis_prints_russian_title(
    repo: YamlTemplateRepository, tmp_path: Path
) -> None:
    project = _create(repo, tmp_path, "vkr", Lang.en, {"name_en": _EN, "name_ru": _RU})
    source = (_base(project) / "topic_presentation/topic_presentation.tex").read_text(encoding="utf-8")

    assert r"\textrussian{\hseTitleRu}" in source
    assert _macro(_base(project), "hseTitleRu") == _RU


@pytest.mark.parametrize("template", _TEMPLATES)
def test__name_ru__espd_program_name_stays_project_name(
    repo: YamlTemplateRepository, tmp_path: Path, template: str
) -> None:
    base = _base(_create(repo, tmp_path, template, Lang.ru, {"name_ru": _RU}, kind=ProjectKind.project))

    espd = sorted(base.glob("*/technical_specification.tex")) + sorted(base.glob("*/source_listing.tex"))
    assert len(espd) >= 2
    for path in espd:
        source = path.read_text(encoding="utf-8")
        name = path.relative_to(base).as_posix()
        assert r"\hseProjectName" in source or r"\projectname" in source, name
        assert r"\hseTopic" not in source, name
        assert r"\hseTitleRu" not in source, name
    assert _macro(base, "hseProjectName") == _NAME
