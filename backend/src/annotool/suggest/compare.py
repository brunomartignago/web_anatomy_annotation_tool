"""Compare two independent labelers of the same page (roadmap 4.2b): a vision agent and the
suggesters. Neither is the truth, so this measures agreement and lists what a person should
settle. Pure functions, no files.

Boxes are paired by geometry only, never by label, so pairing can't inflate the agreement:
1. IoU ≥ MATCH_IOU, best first. A tool box that covers only part of the agent's box is skipped
   when a bigger tool box holds the whole of it (a link's description vs the whole link).
2. What is left pairs when one box holds exactly one box of the other labeler. That is the
   same element drawn tight by one and with its padding by the other.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from annotool.models import Annotation, BBox
from annotool.suggest.base import iou
from annotool.suggest.evaluate import MATCH_IOU

PIECE = 0.85  # a tool box smaller than this share of the agent's, and inside it, is a piece
MAX_PADDING = 6  # how many times bigger the padded box may be than the tight one
INSIDE = 0.8  # share of a box's area that must be inside another to be "part of" it

Relation = Literal["part", "whole", "alone"]


@dataclass
class Comparison:
    pairs: list[tuple[Annotation, Annotation]]  # (agent, tool), same element
    agent_only: list[tuple[Annotation, Relation]]
    tool_only: list[tuple[Annotation, Relation]]
    padded: int = 0  # how many of the pairs come from step 2


def _inside(inner: BBox, outer: BBox) -> float:
    ax, ay, aw, ah = inner
    bx, by, bw, bh = outer
    ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    return ix * iy / (aw * ah)


def relation(box: Annotation, others: Sequence[Annotation]) -> Relation:
    """Why a box has no partner. `part`: the other labeler drew one bigger box over it.
    `whole`: the other labeler split it. `alone`: the other has nothing there. Images are
    ignored as containers, because text on a photo isn't part of the photo's box."""
    if box.labels.get("Form") != "Image" and any(
        _inside(o.bbox, box.bbox) >= INSIDE for o in others
    ):
        return "whole"
    if any(o.labels.get("Form") != "Image" and _inside(box.bbox, o.bbox) >= INSIDE for o in others):
        return "part"
    return "alone"


def _area(box: Annotation) -> float:
    return box.bbox[2] * box.bbox[3]


def _wraps_only(outer: Annotation, index: int, inner: Sequence[Annotation]) -> bool:
    """`outer` holds inner[index] and no other inner box, with a believable padding."""
    return (
        _inside(inner[index].bbox, outer.bbox) >= INSIDE
        and _area(outer) <= MAX_PADDING * _area(inner[index])
        and sum(_inside(b.bbox, outer.bbox) >= INSIDE for b in inner) == 1
    )


def _match_overlapping(
    agent: Sequence[Annotation], tool: Sequence[Annotation]
) -> list[tuple[int, int]]:
    candidates = []
    for ai, a in enumerate(agent):
        wrapped = any(_wraps_only(t, ai, agent) for t in tool)
        for ti, t in enumerate(tool):
            overlap = iou(a.bbox, t.bbox)
            piece = _inside(t.bbox, a.bbox) >= 0.95 and _area(t) < PIECE * _area(a)
            if overlap >= MATCH_IOU and not (piece and wrapped):
                candidates.append((overlap, ai, ti))
    pairs, used_a, used_t = [], set(), set()
    for _, ai, ti in sorted(candidates, key=lambda c: (-c[0], c[1], c[2])):
        if ai not in used_a and ti not in used_t:
            pairs.append((ai, ti))
            used_a.add(ai)
            used_t.add(ti)
    return pairs


def _match_padded(
    outer: Sequence[Annotation], inner: Sequence[Annotation], free_o: set[int], free_i: set[int]
) -> list[tuple[int, int]]:
    pairs = []
    for oi in sorted(free_o):
        held = next((ii for ii in sorted(free_i) if _wraps_only(outer[oi], ii, inner)), None)
        if held is not None:
            pairs.append((oi, held))
            free_i.discard(held)
    return pairs


def compare(agent: Sequence[Annotation], tool: Sequence[Annotation]) -> Comparison:
    pairs = _match_overlapping(agent, tool)
    free_a = set(range(len(agent))) - {a for a, _ in pairs}
    free_t = set(range(len(tool))) - {t for _, t in pairs}
    padded = [(a, t) for t, a in _match_padded(tool, agent, free_t, free_a)]
    free_t -= {t for _, t in padded}
    padded += _match_padded(agent, tool, free_a, free_t)
    free_a -= {a for a, _ in padded}
    return Comparison(
        pairs=[(agent[a], tool[t]) for a, t in pairs + padded],
        agent_only=[(agent[i], relation(agent[i], tool)) for i in sorted(free_a)],
        tool_only=[(tool[i], relation(tool[i], agent)) for i in sorted(free_t)],
        padded=len(padded),
    )


@dataclass
class Agreement:
    both: int  # pairs where both gave a value
    same: int
    kappa: float | None  # agreement beyond chance: 1 = perfect, 0 = as good as guessing
    tool_silent: int  # pairs where only the agent gave a value


def agreement(
    pairs: Sequence[tuple[Mapping[str, str], Mapping[str, str]]], attribute: str
) -> Agreement:
    values = [
        (a[attribute], t[attribute]) for a, t in pairs if a.get(attribute) and t.get(attribute)
    ]
    silent = sum(1 for a, t in pairs if a.get(attribute) and not t.get(attribute))
    n = len(values)
    same = sum(a == t for a, t in values)
    if not n:
        return Agreement(0, 0, None, silent)
    left, right = Counter(a for a, _ in values), Counter(t for _, t in values)
    chance = sum(left[v] * right[v] for v in left) / n**2
    kappa = None if chance == 1 else (same / n - chance) / (1 - chance)
    return Agreement(n, same, kappa, silent)
