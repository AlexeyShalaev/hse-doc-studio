"""Стартовые сценарии реальных паков (`packs/*/templates/*/scenarios/*.yaml`): формат, каноническая запись и прогон.

Файлы лежат рядом с `examples/`, вне каталога версии, и работают как регрессионные тесты пака: после правки версии
видно, какие сценарии «поехали». Тест падает, если файл не читается, записан не каноническим текстом (кнопка
«Записать снимок» в Студии дала бы другие байты) или результат версии разошёлся с утверждениями и снимком; в этом
случае сценарий обновляют сознательно (правкой утверждения или новым снимком).

Сценарий проверяется только на версиях из своего диапазона `versions`: у линии версий могут быть свои сценарии
(например, снимок маршрута линии 2026.1 не подходит линии 2026.2). Вне диапазона прогон сценарий не выполняет и помечает
`unchecked`; это не расхождение. Ни одной подходящей версии у сценария или ни одного подходящего сценария у новейшей
версии это ошибка.

У сценария со снимками по линиям версий (`snapshots`) каждая линия проверяется на старшей версии своего диапазона
(в пределах `versions` сценария), и на этой версии прогон должен выбрать именно её: линия, которую целиком перекрыла
линия выше, это ошибка."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from hse_doc_studio.core.pack_studio.outcome.model import Digest
from hse_doc_studio.core.pack_studio.outcome.scenarios import (
    MAX_SCENARIOS,
    Scenario,
    SnapshotLine,
    parse_scenario,
    scenario_id_of,
    scenario_text,
    snapshot_line_of,
    version_matches,
)
from hse_doc_studio.core.pack_studio.preview import auto_examples
from hse_doc_studio.core.template_versions import parse_version_key
from hse_doc_studio.infra.template.yaml_template_repository import YamlTemplateRepository
from hse_doc_studio.use_cases.pack_studio.outcome.scenario_runner import run_scenarios

# Проход по всем настоящим пакам растёт с каждой новой версией и не влезает в общие 30 секунд.
_REAL_PACKS_TIMEOUT = 120

_PACKS = Path(__file__).resolve().parents[7] / "packs"
TODAY = date(2026, 11, 16)
_FILES = sorted(_PACKS.glob("*/templates/*/scenarios/*.yaml"))


@pytest.fixture(scope="module")
def repo() -> YamlTemplateRepository:
    return YamlTemplateRepository(_PACKS)


def _template(path: Path) -> tuple[str, str]:
    return path.parents[3].name, path.parents[1].name


def _versions(path: Path) -> list[str]:
    folder = path.parents[1] / "versions"
    return sorted((d.name for d in folder.iterdir() if d.is_dir()), key=lambda v: parse_version_key(v) or (0, 0, 0))


def test__real_packs__every_real_template_has_starter_scenarios() -> None:
    templates = {_template(path) for path in _FILES}

    assert {
        ("hse-cs-se", "vkr"),
        ("hse-cs-se", "coursework"),
        ("hse-cs-se", "pp"),
        ("hse-cs-sse", "coursework"),
    } <= templates


@pytest.mark.parametrize("path", _FILES, ids=lambda p: f"{p.parents[3].name}/{p.parents[1].name}/{p.stem}")
def test__real_packs__scenario_file_is_canonical_and_matches_a_real_version(path: Path) -> None:
    text = path.read_text(encoding="utf-8")

    scenario = parse_scenario(text)

    assert scenario_id_of(path.name) == path.stem
    assert scenario_text(scenario) == text, "файл записан не каноническим текстом"
    assert scenario.name.keys() >= {"ru", "en"}
    assert scenario.description.keys() >= {"ru", "en"}
    assert scenario.has_expectation
    assert scenario.snapshot is not None or scenario.snapshots
    assert scenario.assertions
    assert any(version_matches(scenario.versions, v) for v in _versions(path)), "ни одна версия шаблона не подходит"
    for index, line in enumerate(scenario.snapshots):
        assert any(
            version_matches(scenario.versions, v) and version_matches(line.versions, v) for v in _versions(path)
        ), f"snapshots[{index}]: ни одна версия шаблона не подходит"


def _applicable(scenarios: dict[str, Scenario], version_id: str) -> set[str]:
    return {name for name, scenario in scenarios.items() if version_matches(scenario.versions, version_id)}


def _newest(versions: list[str], *patterns: tuple[str, ...]) -> str | None:
    return max((v for v in versions if all(version_matches(p, v) for p in patterns)), key=versions.index, default=None)


def _targets(scenarios: dict[str, Scenario], versions: list[str]) -> set[str]:
    """Версии прогона: новейшая версия шаблона и новейшая версия диапазона каждого сценария, а у снимков по линиям
    новейшая версия каждой линии. Старая линия версий держит свои сценарии и свои снимки."""
    targets = {versions[-1]}
    for name, scenario in scenarios.items():
        lines = scenario.snapshots or (SnapshotLine((), Digest({}, (), (), (), ())),)
        for index, line in enumerate(lines):
            newest = _newest(versions, scenario.versions, line.versions)
            assert newest is not None, f"{name}: snapshots[{index}] не подходит ни одна версия"
            if scenario.snapshots:
                assert snapshot_line_of(scenario, newest) == index, (
                    f"{name}: на {newest} прогон берёт не snapshots[{index}], её перекрывает линия выше"
                )
            targets.add(newest)
    return targets


def test__targets__every_snapshot_line_runs_on_the_newest_version_of_its_range() -> None:
    digest = Digest({}, (), (), (), ())
    versions = ["2026.1.6", "2026.2.0", "2026.2.3", "2026.3.0", "2026.3.1"]
    lined = Scenario(
        name={"ru": "A"},
        versions=("2026.2.*", "2026.3.*"),
        snapshots=(SnapshotLine(("2026.2.*",), digest), SnapshotLine(("2026.3.*",), digest)),
    )
    plain = Scenario(name={"ru": "B"}, versions=("2026.1.*",), snapshot=digest)

    assert _targets({"lined": lined, "plain": plain}, versions) == {"2026.1.6", "2026.2.3", "2026.3.1"}


def test__targets__a_line_shadowed_by_the_line_above__is_reported() -> None:
    digest = Digest({}, (), (), (), ())
    shadowed = Scenario(
        name={"ru": "A"}, snapshots=(SnapshotLine(("2026.*",), digest), SnapshotLine(("2026.3.*",), digest))
    )

    with pytest.raises(AssertionError, match="перекрывает"):
        _targets({"shadowed": shadowed}, ["2026.2.0", "2026.3.0"])


@pytest.mark.timeout(_REAL_PACKS_TIMEOUT)
@pytest.mark.parametrize("template", sorted({_template(path) for path in _FILES}), ids=lambda t: "/".join(t))
def test__real_packs__scenarios_pass_on_the_newest_version_of_their_range(
    repo: YamlTemplateRepository, template: tuple[str, str]
) -> None:
    pack, name = template
    folder = _PACKS / pack / "templates" / name / "scenarios"
    files = sorted(folder.glob("*.yaml"))
    scenarios = {path.stem: parse_scenario(path.read_text(encoding="utf-8")) for path in files}
    assert len(files) <= MAX_SCENARIOS
    versions = _versions(files[0])
    newest = versions[-1]
    assert _applicable(scenarios, newest), f"версия {newest}: ни один сценарий шаблона ей не подходит"
    targets = _targets(scenarios, versions)
    checked: set[str] = set()

    for version_id in sorted(targets, key=versions.index):
        version = repo.get_version(pack, name, version_id)
        assert version is not None
        applicable = _applicable(scenarios, version_id)

        run = run_scenarios(version, tuple(auto_examples(version)), scenarios, TODAY)

        problems = {
            r.scenario: (
                r.status,
                r.message,
                [(f.kind, f.expected, f.actual) for f in r.failures],
                [c.label for c in r.changes],
            )
            for r in run.results
            if r.scenario in applicable and r.status != "passed"
        }
        assert problems == {}, f"версия {version_id}: сценарии разошлись с результатом"
        assert [r.scenario for r in run.results] == list(scenarios)
        # Сценарий вне диапазона на этой версии не выполняется; других причин остаться без проверки у него нет.
        assert {r.scenario for r in run.results if r.status == "unchecked"} == set(scenarios) - applicable
        assert run.coverage.rules_total > 0
        assert (
            run.coverage.rules_covered + run.coverage.rules_half + run.coverage.rules_uncovered
            == run.coverage.rules_total
        )
        checked |= applicable
    assert checked == set(scenarios), "сценарий не проверен ни на одной версии"


def test__real_packs__scenarios_change_nothing_in_released_version_directories() -> None:
    """Сценарии лежат вне каталога версии: дайджесты выпущенных версий (`releases.yaml`) считает `test_releases.py`;
    здесь только положение файлов."""
    for path in _FILES:
        assert path.parent.name == "scenarios"
        assert path.parents[1].joinpath("template.yaml").is_file()
        assert "versions" not in path.relative_to(path.parents[1]).parts
