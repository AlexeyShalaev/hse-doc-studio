"""Авторендер презентаций pptx и RevealJS: Студия перерисовывает их с новыми данными проекта, пока их не правили.

Сквозь HTTP и с настоящим git: смена данных в настройках, правка студента, обновление шаблона после перерисовки и
догон базы, когда свежий рендер пришёл с другой реплики.
"""

from __future__ import annotations

import io
import shutil
import subprocess
import zipfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from dishka import AsyncContainer
from hse_doc_studio.core.repositories import IProjectRepository, ITemplateRepository
from hse_doc_studio.use_cases.template_update.auto_render import AutoRenderService
from httpx import ASGITransport, AsyncClient

from tests.factories import project_api_payload as project_api_payload_real
from tests.fixtures.app import create_test_app, create_test_container
from tests.fixtures.template_pack import (
    PPTX_PATH,
    REVEAL_PATH,
    V1,
    V2,
    build_slides_pack,
    project_payload,
    slide_text,
)

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git binary not available")


@pytest_asyncio.fixture
async def slides(tmp_path: Path) -> AsyncIterator[tuple[AsyncClient, AsyncContainer]]:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    packs_dir = tmp_path / "packs"
    build_slides_pack(packs_dir)
    container = create_test_container(data_dir, packs_dir=packs_dir)
    app = create_test_app(container)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, container
    await container.close()


@pytest_asyncio.fixture
async def client(slides: tuple[AsyncClient, AsyncContainer]) -> AsyncClient:
    return slides[0]


@pytest_asyncio.fixture
async def project(client: AsyncClient, tmp_path: Path) -> dict[str, Any]:
    folder = tmp_path / "proj"
    folder.mkdir()
    resp = await client.post("/api/v1/projects", json=project_payload(folder))
    assert resp.status_code == 201, resp.text
    return resp.json()


def _folder(project: dict[str, Any]) -> Path:
    return Path(project["folder"])


def _slide(project: dict[str, Any]) -> str:
    return slide_text((_folder(project) / PPTX_PATH).read_bytes())


def _reveal(project: dict[str, Any]) -> str:
    return (_folder(project) / REVEAL_PATH).read_text(encoding="utf-8")


async def _patch(client: AsyncClient, project: dict[str, Any], **body: Any) -> None:
    resp = await client.patch(f"/api/v1/projects/{project['id']}", json=body)
    assert resp.status_code == 200, resp.text


async def _compare_paths(client: AsyncClient, project: dict[str, Any]) -> list[str]:
    """Пути, где проект отличается от базы обновления шаблона (нетронутый проект: пусто)."""
    resp = await client.get(f"/api/v1/projects/{project['id']}/template/compare")
    assert resp.status_code == 200, resp.text
    return sorted(f["path"] for f in resp.json()["files"])


def _git(project: dict[str, Any], *args: str) -> str:
    folder = _folder(project)
    out = subprocess.run(
        ["git", "--git-dir", str(folder / ".hse-studio" / "git"), "--work-tree", str(folder), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return out.stdout.strip()


async def test__settings_change__redraws_untouched_slides(client: AsyncClient, project: dict[str, Any]) -> None:
    assert "Курсовой проект" in _slide(project)
    assert "МСПИН261" in _slide(project)

    await _patch(
        client,
        project,
        name="Новая тема",
        authors=[{"name": "Иван Иванов", "group": "МСПИН262", "email": None}],
        supervisor={"name": "Пётр Петров", "role": "university"},
    )

    assert "Новая тема" in _slide(project)
    assert "МСПИН262" in _slide(project)
    assert "<h1>Новая тема</h1>" in _reveal(project)
    assert "Пётр Петров" in _reveal(project)
    # База обновления шаблона идёт за перерисовкой: Студия не считает свой рендер правкой студента.
    assert await _compare_paths(client, project) == []


async def test__edited_file__is_left_alone(client: AsyncClient, project: dict[str, Any]) -> None:
    reveal = _folder(project) / REVEAL_PATH
    mine = _reveal(project).replace("</html>", "<p>Мой слайд</p></html>")
    reveal.write_text(mine, encoding="utf-8", newline="\n")

    await _patch(client, project, name="Новая тема")

    assert _reveal(project) == mine
    assert "Новая тема" in _slide(project)
    assert await _compare_paths(client, project) == [REVEAL_PATH]


async def test__unchanged_data__writes_nothing(client: AsyncClient, project: dict[str, Any]) -> None:
    pptx = _folder(project) / PPTX_PATH
    before = (pptx.read_bytes(), pptx.stat().st_mtime_ns)
    base_before = _git(project, "rev-parse", f"refs/hse/template/{V1}")

    await _patch(client, project, name="Курсовой проект", pinned=True)
    await _patch(client, project, pinned=False)

    assert (pptx.read_bytes(), pptx.stat().st_mtime_ns) == before
    assert _git(project, "rev-parse", f"refs/hse/template/{V1}") == base_before
    # Рабочее дерево не изменилось: снимку истории нечего сохранять.
    assert _git(project, "status", "--porcelain", "--", "presentation") == ""


async def test__template_update_after_redraw__takes_the_new_template(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _patch(client, project, name="Новая тема")

    resp = await client.post(f"/api/v1/projects/{project['id']}/template-update/plan", json={"to_version": V2})
    assert resp.status_code == 200, resp.text
    plan = resp.json()
    actions = {f["path"]: f["action"] for f in plan["files"]}
    assert actions[PPTX_PATH] == "update"
    assert actions[REVEAL_PATH] == "update"

    resp = await client.post(
        f"/api/v1/projects/{project['id']}/template-update/apply",
        json={"to_version": V2, "fingerprint": plan["fingerprint"], "resolutions": {}},
    )
    assert resp.status_code == 200, resp.text
    assert "Новая тема" in _slide(project)
    assert "<a:t>v2</a:t>" in _slide(project)
    assert "<p>v2</p>" in _reveal(project)

    # И на новой версии перерисовка работает: база новой версии записана обновлением.
    await _patch(client, project, name="Третья тема")
    assert "Третья тема" in _slide(project)
    assert "<a:t>v2</a:t>" in _slide(project)


async def test__render_from_another_replica__base_catches_up(
    slides: tuple[AsyncClient, AsyncContainer], project: dict[str, Any]
) -> None:
    client, container = slides
    initial_base = _git(project, "rev-parse", f"refs/hse/template/{V1}")
    await _patch(client, project, name="Новая тема")
    # Другая реплика (git-синхронизация) прислала уже перерисованный файл, а база этой реплики помнит старый рендер.
    _git(project, "update-ref", f"refs/hse/template/{V1}", initial_base)
    assert await _compare_paths(client, project) == [PPTX_PATH, REVEAL_PATH]

    service = await container.get(AutoRenderService)
    loaded = (await container.get(IProjectRepository)).get(_folder(project))
    assert loaded is not None
    assert service.refresh_project(loaded) == []

    assert await _compare_paths(client, project) == []
    # Догнав базу, Студия снова перерисовывает файл при следующей смене данных.
    await _patch(client, project, name="Третья тема")
    assert "Третья тема" in _slide(project)


async def test__refresh_for_one_document__touches_only_its_files(
    slides: tuple[AsyncClient, AsyncContainer], project: dict[str, Any]
) -> None:
    _client, container = slides
    repo = await container.get(IProjectRepository)
    loaded = repo.get(_folder(project))
    assert loaded is not None
    # Данные поменялись мимо настроек (например, project.json пришёл синхронизацией): перерисует сборка.
    loaded.name = "Тема из синхронизации"
    repo.save(loaded)
    service = await container.get(AutoRenderService)
    templates = await container.get(ITemplateRepository)
    version = templates.get_version(loaded.lock.pack_id, loaded.lock.template_id, loaded.lock.version)
    assert version is not None
    report = next(d for d in loaded.documents if d.def_id == "report")
    presentation = next(d for d in loaded.documents if d.def_id == "presentation")

    assert service.refresh(loaded, version, doc=report) == []
    assert "Курсовой проект" in _slide(project)

    assert sorted(service.refresh(loaded, version, doc=presentation)) == [PPTX_PATH, REVEAL_PATH]
    assert "Тема из синхронизации" in _slide(project)


@pytest.mark.parametrize(("template_id", "version"), [("coursework", "2026.3.1"), ("vkr", "2026.2.1")])
async def test__real_pack__topic_change_reaches_the_slides(
    test_app: AsyncClient, tmp_path: Path, template_id: str, version: str
) -> None:
    folder = tmp_path / template_id
    folder.mkdir()
    payload = {**project_api_payload_real(str(folder)), "template_id": template_id, "version": version}
    resp = await test_app.post("/api/v1/projects", json=payload)
    assert resp.status_code == 201, resp.text
    project = resp.json()
    pptx = folder / "presentation" / "pptx" / "presentation.pptx"
    reveal = folder / "presentation" / "reveal" / "index.html"
    before = (pptx.read_bytes(), reveal.read_bytes())

    # Те же данные: рендер детерминирован, файлы не переписываются.
    await _patch(test_app, project, name="Test VKR")
    assert (pptx.read_bytes(), reveal.read_bytes()) == before

    await _patch(test_app, project, name="Тема & Ко", meta={"name_en": "Topic and Co"})

    slides = _all_slides(pptx.read_bytes())
    assert "Тема &amp; Ко" in slides
    assert "Тема &amp; Ко" in reveal.read_text(encoding="utf-8")
    assert await _compare_paths(test_app, project) == []


def _all_slides(content: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return "".join(
            archive.read(name).decode("utf-8") for name in archive.namelist() if name.startswith("ppt/slides/slide")
        )


async def test__team__each_author_gets_their_own_slides(test_app: AsyncClient, tmp_path: Path) -> None:
    folder = tmp_path / "team"
    folder.mkdir()
    authors = [
        {"name": "Ivan Ivanov", "group": "G1", "email": None, "topic": "Topic one"},
        {"name": "Petr Petrov", "group": "G2", "email": None, "topic": "Topic two"},
    ]
    payload = {
        **project_api_payload_real(str(folder)),
        "template_id": "coursework",
        "version": "2026.3.1",
        "kind": "project",
        "staffing": "team",
        "lang": "en",
        "authors": authors,
    }
    resp = await test_app.post("/api/v1/projects", json=payload)
    assert resp.status_code == 201, resp.text
    project = resp.json()
    slugs = [a["slug"] for a in project["authors"]]
    pptx = {slug: folder / slug / "presentation" / "pptx" / "presentation.pptx" for slug in slugs}
    reveal = {slug: folder / slug / "presentation" / "reveal" / "index.html" for slug in slugs}
    assert "Topic one" in _all_slides(pptx[slugs[0]].read_bytes())
    # Второй автор правил свою HTML-презентацию: её Студия не трогает.
    mine = reveal[slugs[1]].read_text(encoding="utf-8") + "<!-- мой слайд -->\n"
    reveal[slugs[1]].write_text(mine, encoding="utf-8", newline="\n")
    petrov_pptx = pptx[slugs[1]].read_bytes()

    renamed = [{**project["authors"][0], "topic": "Topic one, revised"}, project["authors"][1]]
    await _patch(test_app, project, authors=renamed)

    assert "Topic one, revised" in _all_slides(pptx[slugs[0]].read_bytes())
    assert "Topic one, revised" in reveal[slugs[0]].read_text(encoding="utf-8")
    assert pptx[slugs[1]].read_bytes() == petrov_pptx
    assert reveal[slugs[1]].read_text(encoding="utf-8") == mine
    assert await _compare_paths(test_app, project) == [f"{slugs[1]}/presentation/reveal/index.html"]
