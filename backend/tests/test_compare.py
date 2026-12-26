"""Comparing two labelers (roadmap 4.2b)."""

import pytest

from annotool.models import Annotation
from annotool.suggest.compare import agreement, compare


def box(box_id, bbox, form="Typo", source="llm"):
    return Annotation(
        id=box_id, kind="element", bbox=bbox, labels={"Form": form}, source=source,
        status="suggested",
    )  # fmt: skip


def test_compare_pairs_boxes_and_explains_the_rest():
    agent = [
        box("same", (0, 0, 100, 20)),
        box("whole", (0, 100, 100, 100)),  # the tool split this in two
        box("photo", (300, 0, 200, 200), "Image"),
        box("missed", (0, 900, 50, 20)),
    ]
    tool = [
        box("same2", (2, 0, 100, 20)),
        box("half1", (0, 100, 100, 40)),
        box("half2", (0, 160, 100, 40)),
        box("on-photo", (320, 20, 50, 20)),
    ]
    result = compare(agent, tool)
    assert [(a.id, t.id) for a, t in result.pairs] == [("same", "same2")]
    assert {b.id: r for b, r in result.agent_only} == {
        "whole": "whole", "photo": "alone", "missed": "alone",
    }  # fmt: skip
    assert {b.id: r for b, r in result.tool_only} == {
        "half1": "part", "half2": "part", "on-photo": "alone",
    }  # fmt: skip


def test_padded_links_are_the_same_element():
    agent = [
        box("tight", (110, 10, 60, 14)),
        box("a", (0, 100, 40, 10)),
        box("b", (0, 120, 40, 10)),
    ]
    tool = [box("link", (100, 0, 80, 34)), box("card", (0, 95, 60, 50))]
    result = compare(agent, tool)
    assert [(a.id, t.id) for a, t in result.pairs] == [("tight", "link")]
    assert result.padded == 1
    assert [(b.id, r) for b, r in result.tool_only] == [("card", "whole")]  # holds two boxes


def test_the_whole_link_beats_its_biggest_piece():
    agent = [box("entry", (0, 0, 100, 60))]
    tool = [box("link", (0, 0, 140, 64)), box("description", (0, 15, 100, 45))]
    assert [t.id for _, t in compare(agent, tool).pairs] == ["link"]
    assert [t.id for _, t in compare(agent, tool[1:]).pairs] == ["description"]
    wide = [box("link", (0, 0, 300, 64)), tool[1]]  # IoU under 0.5, still the whole link
    assert [t.id for _, t in compare(agent, wide).pairs] == ["link"]


def test_agreement_discounts_chance_and_counts_silence_apart():
    pairs = [({"F": "a"}, {"F": "a"}), ({"F": "a"}, {"F": "b"}), ({"F": "b"}, {"F": "b"}),
             ({"F": "b"}, {"F": "b"}), ({"F": "b"}, {})]  # fmt: skip
    result = agreement(pairs, "F")
    assert (result.both, result.same, result.tool_silent) == (4, 3, 1)
    assert result.kappa == pytest.approx(0.5)
    assert agreement([({"F": "a"}, {"F": "a"})], "F").kappa is None  # only one value: undefined
    assert agreement([], "F").both == 0
