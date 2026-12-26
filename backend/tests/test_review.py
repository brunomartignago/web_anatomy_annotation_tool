"""The review of agent/suggester disagreements (roadmap 4.2b)."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from PIL import Image

from annotool.agent import prepare, submit
from annotool.review import (
    accuracy_markdown,
    apply_decisions,
    build_review,
    make_items,
    make_questions,
    settle,
)
from annotool.suggest.base import AddBox
from annotool.suggest.compare import compare
from annotool.suggest.evaluate import ground_truth
from annotool.taxonomy import load_taxonomy

TAXONOMY = load_taxonomy(Path(__file__).parents[2] / "taxonomies" / "web-ui.yaml")
NOW = datetime(2026, 12, 26, tzinfo=UTC)
TEXT = {"Form": "Typo", "Function": "Text", "Component": "Blank", "Taxonomy": "Column 0"}
COMPONENT = "label|Component|Menu|Blank"


class FakeTool:
    id = "dom"

    def suggest(self, context):
        no_section = {k: v for k, v in TEXT.items() if k != "Taxonomy"}
        return [
            AddBox(bbox=(10, 10, 100, 20), labels=no_section),
            AddBox(bbox=(10, 60, 100, 20), labels=no_section),
            AddBox(bbox=(10, 150, 40, 20), labels=no_section),
        ]


@pytest.fixture
def review(tmp_path):
    folder = tmp_path / "projects" / "real" / "pages" / "a_com"
    folder.mkdir(parents=True)
    Image.new("RGB", (300, 200), "white").save(folder / "page.png")
    meta = {"page_id": "a_com", "url": "https://a.com", "width": 300, "height": 200}
    (folder / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    (folder / "dom.json").write_text("{}", encoding="utf-8")
    [blind] = prepare(tmp_path, "real", ["a_com"], "blind")
    boxes = [
        {"bbox": [10, 10, 100, 20], "labels": TEXT, "name": "same </script>"},
        {"bbox": [10, 60, 100, 20], "labels": {**TEXT, "Component": "Menu"}},
    ]
    (blind / "labels.json").write_text(json.dumps({"boxes": boxes}), encoding="utf-8")
    submit(blind, TAXONOMY)
    out = tmp_path / "projects" / "blind" / "review"
    report = build_review(tmp_path, "real", "blind", out, TAXONOMY, [FakeTool()])
    return tmp_path, out, report


def test_build_groups_the_questions_and_keeps_page_text_inert(review):
    _, out, report = review
    data = json.loads((out / "review.json").read_text("utf-8"))
    assert [q["key"] for q in data["questions"]] == [COMPONENT, "only|tool|alone|Typo · Text"]
    assert len(data["spot"]) == 1
    html = (out / "index.html").read_text("utf-8")
    assert html.count("data:image/webp;base64,") == len(data["items"]) == 3
    assert "same </script>" not in html
    assert "| Component | 1/2 (50%) |" in report
    assert "| Taxonomy | 0/0 (—) | — | 2 |" in report  # silence isn't disagreement


def decisions(out, **parts):
    created = json.loads((out / "review.json").read_text("utf-8"))["created_at"]
    return {"review": created, "answers": {}, "overrides": {}, "spot": {}, **parts}


def test_apply_writes_a_new_project_with_the_answers(review):
    data_dir, out, _ = review
    answers = {COMPONENT: "Menu", "only|tool|alone|Typo · Text": "drop"}
    counts = apply_decisions(data_dir, out, decisions(out, answers=answers), "done", TAXONOMY)
    assert counts == {"accepted": 1, "edited": 1, "rejected": 1}
    page = data_dir / "projects/done/pages/a_com"
    boxes = json.loads((page / "annotations.json").read_text("utf-8"))["annotations"]
    edited = next(b for b in boxes if b["status"] == "edited")
    assert edited["labels"] == {**TEXT, "Component": "Menu"}
    assert edited["label_sources"]["Component"] == "human"
    assert edited["label_sources"]["Taxonomy"] == "llm"  # the tool had no answer
    assert not (data_dir / "projects/real/pages/a_com/annotations.json").exists()
    with pytest.raises(ValueError, match="already has"):
        apply_decisions(data_dir, out, decisions(out), "done", TAXONOMY)
    with pytest.raises(ValueError, match="another review"):
        apply_decisions(data_dir, out, {**decisions(out), "review": "x"}, "other", TAXONOMY)


def test_accuracy_scores_both_against_the_answers(review):
    _, out, _ = review
    data = json.loads((out / "review.json").read_text("utf-8"))
    answers = {COMPONENT: "Menu", "only|tool|alone|Typo · Text": "drop"}
    spot = {data["spot"][0]: "right"}
    report = accuracy_markdown(data, decisions(out, answers=answers, spot=spot), list(TEXT))
    assert "| Elements found | 2/2 (100%) | 2/2 (100%) |" in report
    assert "| Boxes worth keeping | 2/3 (67%) | 2/2 (100%) |" in report
    assert "| Component right | 1/2 (50%) | 2/2 (100%) |" in report
    assert "| Taxonomy right | 0/0 (—), 2 not labeled | 2/2 (100%) |" in report
    assert "Spot check: 1/1 (100%) right." in report
    open_box = accuracy_markdown(data, decisions(out), list(TEXT))
    assert "| Boxes worth keeping | 1/1 (100%) | 1/1 (100%) |" in open_box


def test_unanswered_overridden_and_wrong_boxes(review):
    _, out, _ = review
    items = json.loads((out / "review.json").read_text("utf-8"))["items"]
    disputed = next(i for i in items if i["asks"] == [COMPONENT])
    agreed = next(i for i in items if not i["asks"])
    assert settle(disputed, {}, {}, {}, NOW).status == "suggested"
    override = {f"{disputed['id']}|{COMPONENT}": "Card"}
    box = settle(disputed, {COMPONENT: "Menu"}, override, {}, NOW)
    assert box.labels["Component"] == "Card"
    assert settle(agreed, {}, {}, {agreed["id"]: "wrong"}, NOW).status == "suggested"
    # Reviewed suggestions never become "independent" ground truth.
    assert ground_truth([settle(agreed, {}, {}, {}, NOW)]) == []


def test_advice_reaches_the_question():
    items = [{"id": "p:0", "asks": [COMPONENT]}]
    [question] = make_questions(items, TAXONOMY, {COMPONENT: {"answer": "Menu", "why": "nav"}})
    assert (question["advice"], question["why"]) == ("Menu", "nav")
    assert "Card" in question["others"] and "Menu" not in question["others"]
    assert make_items("p", compare([], []), ["Form"], {}) == []
