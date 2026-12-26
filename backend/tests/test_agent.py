"""The blind labeling agent's tools (roadmap 4.2b)."""

import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from annotool.agent import InvalidLabels, parse_labels, prepare, render_view, submit, tighten
from annotool.taxonomy import load_taxonomy

TAXONOMY = load_taxonomy(Path(__file__).parents[2] / "taxonomies" / "web-ui.yaml")
LABELS = {"Form": "Typo", "Function": "Text", "Component": "Blank", "Taxonomy": "Column 0"}


@pytest.fixture
def captured(tmp_path):
    folder = tmp_path / "projects" / "real" / "pages" / "a_com"
    folder.mkdir(parents=True)
    img = Image.new("RGB", (300, 200), "white")
    ImageDraw.Draw(img).rectangle([50, 60, 149, 79], fill="black")  # "text" 100×20
    img.save(folder / "page.png")
    meta = {"page_id": "a_com", "url": "https://a.com", "dom_elements": 9, "width": 300}
    (folder / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    (folder / "dom.json").write_text("{}", encoding="utf-8")
    (folder / "annotations.json").write_text("{}", encoding="utf-8")
    return tmp_path


def test_prepare_copies_nothing_that_gives_the_answers_away(captured):
    [folder] = prepare(captured, "real", ["a_com"], "blind")
    assert sorted(p.name for p in folder.iterdir()) == ["meta.json", "page.png"]
    assert "dom_elements" not in json.loads((folder / "meta.json").read_text("utf-8"))
    with pytest.raises(ValueError):
        prepare(captured, "real", ["a_com"], "real")


def test_tighten_trims_margins_and_grows_over_cut_text():
    img = Image.new("RGB", (300, 200), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([50, 60, 149, 79], fill="black")
    assert tighten(img, (40, 50, 130, 45)) == (50, 60, 100, 20)
    # 5 px short on the right and 4 at the bottom; mostly background so it isn't a photo
    assert tighten(img, (30, 30, 115, 46)) == (50, 60, 100, 20)
    assert tighten(img, (200, 100, 50, 50)) == (200, 100, 50, 50)  # nothing there


def test_tighten_leaves_photos_alone():
    img = Image.effect_noise((200, 200), 200).convert("RGB")
    assert tighten(img, (20, 20, 100, 60)) == (20, 20, 100, 60)


def test_tighten_gives_up_when_the_ink_never_ends():
    img = Image.new("RGB", (100, 100), "black")  # a white badge with a hole, on black
    draw = ImageDraw.Draw(img)
    draw.rectangle([30, 30, 69, 69], fill="white")
    draw.rectangle([0, 48, 99, 52], fill="black")
    assert tighten(img, (30, 30, 40, 40)) == (30, 30, 40, 40)


def test_view_has_rulers_and_stays_on_the_page(captured):
    image = captured / "projects/real/pages/a_com/page.png"
    view = render_view(image, (200, 100, 400, 400), scale=2, boxes=[(210, 110, 20, 20)])
    assert view.size == (244, 244)  # 100×100 left of the page, ×2, plus the rulers
    with pytest.raises(ValueError):
        render_view(image, (900, 0, 10, 10))


def test_parse_reports_every_problem_at_once():
    boxes = [
        {"bbox": [0, 0, 10, 10], "labels": {**LABELS, "Taxonomy": "Overlay"}},  # proposed
        {"bbox": [295, 0, 10, 10], "labels": {"Form": "Typo", "Colour": "x"}},
    ]
    with pytest.raises(InvalidLabels) as exc:
        parse_labels(json.dumps({"boxes": boxes}), TAXONOMY, 300, 200)
    text = str(exc.value)
    assert "Overlay" in text and "not inside" in text and "Colour" in text
    assert "Function is missing" in text


def test_submit_writes_unreviewed_llm_suggestions(captured):
    [folder] = prepare(captured, "real", ["a_com"], "blind")
    boxes = [
        {"bbox": [40, 50, 130, 45], "labels": LABELS, "sure": "medium", "name": "title"},
        {"bbox": [40, 50, 130, 45], "labels": {**LABELS, "Function": "Button"}},
    ]
    (folder / "labels.json").write_text(json.dumps({"boxes": boxes}), encoding="utf-8")
    submit(folder, TAXONOMY)
    saved = json.loads((folder / "annotations.json").read_text("utf-8"))["annotations"]
    assert saved[0]["bbox"] == [50, 60, 100, 20]
    assert saved[1]["bbox"] == [40, 50, 130, 45]  # a button keeps its painted area
    assert {(b["source"], b["status"]) for b in saved} == {("llm", "suggested")}
    assert saved[0]["confidence"]["Form"] == 0.6
