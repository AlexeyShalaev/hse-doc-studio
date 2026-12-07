"""Две Студии и презентации, которые Студия перерисовывает сама (авторендер pptx и RevealJS).

Анна и Борис меняют данные проекта в настройках, у каждого нетронутая презентация перерисовывается по-своему. Такая
перерисовка не правка человека: синхронизация не должна сталкивать её ни конфликтом текста, ни копией проигравшего
pptx, а после слияния презентация у обоих соответствует слитым данным и дальше перерисовывается как прежде. Ручная
правка презентации остаётся правкой: она побеждает перерисовку, а две ручные правки одного места дают конфликт.
"""

from __future__ import annotations

import io
import zipfile

import pytest

from tests.fixtures.git_remote import BareRemote
from tests.fixtures.template_pack import pptx_bytes
from tests.integration.api.git_sync.studios import Studio, share_project, with_line

# Две Студии и десятки настоящих запусков git: на загруженной машине 30 секунд по умолчанию мало.
pytestmark = [pytest.mark.integration, pytest.mark.timeout(180)]

PPTX = "presentation/pptx/presentation.pptx"
REVEAL = "presentation/reveal/index.html"
# Строка комментария в начале RevealJS: далеко от строк с данными проекта.
_COMMENT_LINE = 4


def _slides(studio: Studio) -> str:
    with zipfile.ZipFile(io.BytesIO(studio.file(PPTX).read_bytes())) as archive:
        return "".join(
            archive.read(name).decode("utf-8") for name in archive.namelist() if name.startswith("ppt/slides/slide")
        )


async def _patch(studio: Studio, **body: object) -> None:
    resp = await studio.client.patch(f"/api/v1/projects/{studio.id}", json=body)
    assert resp.status_code == 200, resp.text


def _conflict_copies(studio: Studio) -> list[str]:
    return [path for path in studio.tracked() if ".conflict-" in path]


async def test__both_change_project_data__slides_merge_quietly_and_follow_the_merged_data(
    anna: Studio, boris: Studio, bare_remote: BareRemote
) -> None:
    await share_project(anna, boris, bare_remote)
    await _patch(anna, name="Тема Анны")
    await _patch(boris, meta={"year": "2031"})
    # Обе презентации перерисованы, каждая со своими данными: обычное слияние столкнуло бы их.
    assert "Тема Анны" in _slides(anna)
    assert "2031" in _slides(boris)
    assert "Тема Анны" not in _slides(boris)

    assert (await anna.sync_ok()).outcome == "pushed"
    merged = await boris.sync_ok()

    assert merged.outcome == "merged", merged
    assert merged.conflicts is None
    assert not [change for change in merged.auto if change.path in (PPTX, REVEAL)]
    assert (await anna.sync_ok()).outcome == "fast_forwarded"
    for studio in (anna, boris):
        slides, reveal = _slides(studio), studio.read(REVEAL)
        assert "Тема Анны" in slides
        assert "2031" in slides
        assert "Тема Анны" in reveal
        assert "2031" in reveal
        assert _conflict_copies(studio) == []
    assert anna.tracked_content() == boris.tracked_content()
    assert anna.dirty() == boris.dirty() == ""
    for studio in (boris, anna):
        assert (await studio.sync_ok()).outcome == "up_to_date"

    # База шаблона догнала слитый рендер у обоих: следующая смена данных снова перерисовывает презентацию.
    await _patch(anna, name="Тема после слияния")
    await _patch(boris, meta={"year": "2032"})
    assert "Тема после слияния" in _slides(anna)
    assert "2032" in boris.read(REVEAL)


async def test__hand_edited_slides__win_over_a_redraw_and_still_conflict_with_each_other(
    anna: Studio, boris: Studio, bare_remote: BareRemote
) -> None:
    await share_project(anna, boris, bare_remote)
    own_pptx = pptx_bytes("<p:sld><a:t>Слайд Анны</a:t></p:sld>")
    # Анна правит презентацию руками: заменяет pptx и пишет строку в RevealJS.
    anna.write(PPTX, own_pptx)
    await anna.put(REVEAL, with_line(anna.read(REVEAL), _COMMENT_LINE, "  Анна: своя пометка"))
    # Борис меняет тему (обе его презентации перерисованы), потом правит ту же строку RevealJS.
    await _patch(boris, name="Тема Бориса")
    assert "Тема Бориса" in _slides(boris)
    await boris.put(REVEAL, with_line(boris.read(REVEAL), _COMMENT_LINE, "  Борис: своя пометка"))

    assert (await anna.sync_ok()).outcome == "pushed"
    stopped = await boris.sync_ok()

    # pptx: у Бориса только перерисовка, у Анны правка, и правка побеждает без копии. RevealJS правили оба.
    assert stopped.outcome == "conflicts", stopped
    session = await boris.session()
    assert {f.path for f in session.files if f.action == "conflict"} == {REVEAL}
    solved = await boris.resolve_all("theirs")
    assert solved.outcome == "merged"
    assert (await anna.sync_ok()).outcome == "fast_forwarded"
    for studio in (anna, boris):
        assert studio.file(PPTX).read_bytes() == own_pptx
        reveal = studio.read(REVEAL)
        assert reveal.splitlines()[_COMMENT_LINE - 1] == "  Анна: своя пометка"
        # Перерисовка Бориса в строках вдали от спорной слилась сама.
        assert "Тема Бориса" in reveal
        assert _conflict_copies(studio) == []
    assert anna.tracked_content() == boris.tracked_content()

    # Правленая презентация больше не перерисовывается.
    await _patch(anna, name="Ещё одна тема")
    assert anna.file(PPTX).read_bytes() == own_pptx
    assert "Ещё одна тема" not in anna.read(REVEAL)
