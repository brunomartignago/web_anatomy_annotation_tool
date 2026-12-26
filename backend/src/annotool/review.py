"""Turn two labelers' disagreements into a short review for a person (roadmap 4.2b).

`build_review` compares the blind agent with the suggesters and writes a folder with
`review.json` (everything, frozen) and `index.html` (the questions, grouped, with the crops
embedded so the file works on its own). The person answers there and downloads
`decisions.json`. `apply_decisions` then writes the settled boxes to a new project. The
original projects are never changed.

A question covers all boxes with the same disagreement, and any box in it can be answered
differently. A random sample of boxes both labelers agreed on is included too, because two
labelers can share a mistake.
"""

import base64
import io
import json
import random
import shutil
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from annotool.models import Annotation
from annotool.project import ensure_project, page_dir, write_json_atomic
from annotool.server.store import PageStore
from annotool.suggest.base import Suggester, run_suggesters
from annotool.suggest.compare import Agreement, Comparison, agreement, compare
from annotool.suggest.evaluate import PageEval, evaluate, fraction, ground_truth
from annotool.taxonomy import Taxonomy

SPOT_CHECKS = 30
THUMB = (380, 260)
RELATION_TEXT = {
    "part": "already covered by one bigger box from the other labeler",
    "whole": "split into smaller boxes by the other labeler",
    "alone": "not boxed at all by the other labeler",
}
TEMPLATE = Path(__file__).with_name("review.html")


def _title(attribute: str, taxonomy: Taxonomy) -> str:
    found = next((a for a in taxonomy.attributes if a.id == attribute), None)
    return (found.label or found.id) if found else attribute


def make_items(
    page_id: str, result: Comparison, attributes: Sequence[str], names: Mapping[str, str]
) -> list[dict[str, Any]]:
    """One item per element. `asks` maps a question key to nothing to decide yet: the
    attributes in dispute (`label|…`) or whether to keep the box (`only|…`)."""
    items = []
    for agent, tool in result.pairs:
        asks = [
            f"label|{a}|{agent.labels[a]}|{tool.labels[a]}"
            for a in attributes
            if agent.labels.get(a) and tool.labels.get(a) and agent.labels[a] != tool.labels[a]
        ]
        items.append(
            {
                "page": page_id,
                "who": "both",
                "name": names.get(agent.id, ""),
                "note": agent.note,
                "asks": asks,
                # The DOM box is exact, so it wins. The agent fills what the tool left empty.
                "box": tool.model_dump(mode="json", exclude_none=True),
                "labels": {**agent.labels, **tool.labels},
                "sources": {a: "dom" if a in tool.labels else "llm" for a in agent.labels},
            }
        )
    for who, group in (("agent", result.agent_only), ("tool", result.tool_only)):
        for box, relation in group:
            kind = f"{box.labels.get('Form', '?')} · {box.labels.get('Function', '?')}"
            items.append(
                {
                    "page": page_id,
                    "who": who,
                    "name": names.get(box.id, ""),
                    "note": box.note,
                    "asks": [f"only|{who}|{relation}|{kind}"],
                    "box": box.model_dump(mode="json", exclude_none=True),
                    "labels": dict(box.labels),
                    "sources": dict.fromkeys(box.labels, box.source),
                }
            )
    for i, item in enumerate(items):
        item["id"] = f"{page_id}:{i}"
    return items


def make_questions(
    items: Sequence[Mapping[str, Any]], taxonomy: Taxonomy, advice: Mapping[str, Mapping[str, str]]
) -> list[dict[str, Any]]:
    """Group items by question, biggest first. `advice` holds a recommended answer and why."""
    grouped: dict[str, list[str]] = defaultdict(list)
    for item in items:
        for key in item["asks"]:
            grouped[key].append(item["id"])
    options = {a.id: [o.value for o in a.options if o.is_active] for a in taxonomy.attributes}
    questions = []
    for key, ids in grouped.items():
        parts = key.split("|")
        if parts[0] == "label":
            _, attribute, agent, tool = parts
            question = {
                "title": f"{_title(attribute, taxonomy)}: {agent} or {tool}?",
                "detail": f"The agent says {agent}. The tool says {tool}.",
                "choices": [agent, tool],
                "others": [v for v in options[attribute] if v not in (agent, tool)],
            }
        else:
            _, who, relation, kind = parts
            kind = " · ".join(v for v in kind.split(" · ") if v != "?") or "unlabeled"
            question = {
                "title": f"Keep these {kind} boxes?",
                "detail": f"Only the {who} boxed them. They're {RELATION_TEXT[relation]}.",
                "choices": ["keep", "drop"],
                "others": [],
            }
        hint = advice.get(key, {})
        questions.append(
            {
                "key": key,
                "type": parts[0],
                "items": ids,
                **question,
                "advice": hint.get("answer"),
                "why": hint.get("why"),
            }
        )
    return sorted(questions, key=lambda q: (-len(q["items"]), q["key"]))


def spot_checks(items: Sequence[Mapping[str, Any]], count: int = SPOT_CHECKS) -> list[str]:
    """A repeatable random sample of the boxes both labelers agree on."""
    agreed = [i["id"] for i in items if i["who"] == "both" and not i["asks"]]
    return sorted(random.Random(42).sample(agreed, min(count, len(agreed))))


def crop(img: Image.Image, bbox: Sequence[float]) -> Image.Image:
    """The element with some surroundings, outlined."""
    x, y, w, h = bbox
    pad = 30 + 0.15 * max(w, h)
    cw, ch = max(w + 2 * pad, THUMB[0]), max(h + 2 * pad, THUMB[1] / 2)
    left = max(0, min(x + w / 2 - cw / 2, img.width - cw))
    top = max(0, min(y + h / 2 - ch / 2, img.height - ch))
    area = (int(left), int(top), int(min(img.width, left + cw)), int(min(img.height, top + ch)))
    out = img.crop(area)
    scale = min(1.0, THUMB[0] / out.width, THUMB[1] / out.height)
    out = out.resize((max(1, round(out.width * scale)), max(1, round(out.height * scale))))
    a, b = (x - area[0]) * scale, (y - area[1]) * scale
    ImageDraw.Draw(out).rectangle(
        [a - 2, b - 2, a + w * scale + 2, b + h * scale + 2], outline=(255, 0, 110), width=2
    )
    return out


def _agent_names(folder: Path, boxes: Sequence[Annotation]) -> dict[str, str]:
    raw = json.loads((folder / "labels.json").read_text(encoding="utf-8"))["boxes"]
    return {b.id: r.get("name", "") for b, r in zip(boxes, raw, strict=True)}


def build_review(
    data_dir: Path,
    source: str,
    blind: str,
    out: Path,
    taxonomy: Taxonomy,
    suggesters: Sequence[Suggester],
    advice: Mapping[str, Mapping[str, str]] | None = None,
) -> str:
    """Write the review folder and return the comparison as Markdown."""
    store = PageStore(data_dir, taxonomy)
    attributes = [a.id for a in taxonomy.attributes]
    items: list[dict[str, Any]] = []
    rows: list[tuple[str, Comparison]] = []
    human: list[tuple[str, PageEval, PageEval]] = []
    images: dict[str, str] = {}
    out.mkdir(parents=True, exist_ok=True)
    for summary in store.list_pages(blind):
        folder = page_dir(data_dir, blind, summary.id)
        if not (folder / "annotations.json").exists():
            continue
        agent = store.load(blind, summary.id).page.annotations
        real = store.load(source, summary.id)
        blank = real.page.model_copy(update={"annotations": []})
        tool, _ = run_suggesters(blank, suggesters, taxonomy=taxonomy, folder=real.folder)
        result = compare(agent, tool.annotations)
        rows.append((summary.id, result))
        page_items = make_items(summary.id, result, attributes, _agent_names(folder, agent))
        if truth := ground_truth(real.page.annotations):
            human.append(
                (summary.id, evaluate(truth, agent, []), evaluate(truth, tool.annotations, []))
            )
        with Image.open(real.folder / "page.png") as img:
            rgb = img.convert("RGB")
        for item in page_items:
            buffer = io.BytesIO()
            crop(rgb, item["box"]["bbox"]).save(buffer, "WEBP", quality=75)
            encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
            images[item["id"]] = f"data:image/webp;base64,{encoded}"
        items += page_items
    if not items:
        raise ValueError(f"no labeled pages in {blind!r}")
    data = {
        "source": source,
        "created_at": datetime.now(UTC).isoformat(),
        "items": items,
        "questions": make_questions(items, taxonomy, advice or {}),
        "spot": spot_checks(items),
    }
    write_json_atomic(out / "review.json", data)
    payload = json.dumps({**data, "images": images}, ensure_ascii=False).replace("<", "\\u003c")
    html = TEMPLATE.read_text(encoding="utf-8").replace("/*DATA*/null", payload)
    (out / "index.html").write_text(html, encoding="utf-8", newline="\n")
    return comparison_markdown(rows, human, attributes)


def comparison_markdown(
    rows: Sequence[tuple[str, Comparison]],
    human: Sequence[tuple[str, PageEval, PageEval]],
    attributes: Sequence[str],
) -> str:
    lines = [
        "| Page | Agent | Tool | Same element (padding differs) | Only agent | Only tool |",
        "|---|---|---|---|---|---|",
    ]
    total, padded = [0] * 5, sum(c.padded for _, c in rows)
    for page_id, c in rows:
        n, a, t = len(c.pairs), len(c.agent_only), len(c.tool_only)
        counts = [n + a, n + t, n, a, t]
        total = [x + y for x, y in zip(total, counts, strict=True)]
        lines.append(f"| {page_id} | {counts[0]} | {counts[1]} | {n} ({c.padded}) | {a} | {t} |")
    lines.append(
        f"| **All** | {total[0]} | {total[1]} | {total[2]} ({padded}) | {total[3]} | {total[4]} |"
    )
    pairs = [(a.labels, t.labels) for _, c in rows for a, t in c.pairs]
    lines += [
        "",
        "| Attribute | Same label | Kappa | Tool gave no label |",
        "|---|---|---|---|",
    ]
    for attribute in attributes:
        s: Agreement = agreement(pairs, attribute)
        kappa = "—" if s.kappa is None else f"{s.kappa:.2f}"
        lines.append(f"| {attribute} | {fraction(s.same, s.both)} | {kappa} | {s.tool_silent} |")
    if human:
        lines += [
            "",
            "| Against boxes drawn by hand | Found | Of its own boxes, matched |",
            "|---|---|---|",
        ]
        for page_id, agent, tool in human:
            for who, r in (("agent", agent), ("tool", tool)):
                lines.append(
                    f"| {page_id}, {who} | {fraction(r.matched, r.truth)} "
                    f"| {fraction(r.matched, r.proposed)} |"
                )
    return "\n".join(lines)


# ── Applying the answers ──


def settle(
    item: Mapping[str, Any],
    answers: Mapping[str, str],
    overrides: Mapping[str, str],
    spot: Mapping[str, str],
    now: datetime,
) -> Annotation:
    """The final box. Unanswered questions leave it `suggested`; `drop` makes it `rejected`.

    `source` stays `dom` or `llm`: a reviewed suggestion isn't an independent hand-made box,
    and `evaluate.ground_truth` must keep leaving it out."""
    labels, sources = dict(item["labels"]), dict(item["sources"])
    changed, open_questions, dropped = False, False, False
    for key in item["asks"]:
        answer = overrides.get(f"{item['id']}|{key}") or answers.get(key)
        if not answer:
            open_questions = True
        elif key.startswith("only|"):
            dropped = answer == "drop"
        else:
            attribute = key.split("|")[1]
            changed |= labels[attribute] != answer
            labels[attribute], sources[attribute] = answer, "human"
    if spot.get(item["id"]) == "wrong":
        open_questions = True
    status = "rejected" if dropped else "suggested" if open_questions else "accepted"
    if changed and status == "accepted":
        status = "edited"
    box = {k: v for k, v in item["box"].items() if k not in ("confidence", "note")}
    return Annotation.model_validate(
        {
            **box,
            "labels": labels,
            "label_sources": sources,
            "status": status,
            "note": item.get("note"),
            "updated_at": now,
        }
    )


def accuracy_markdown(
    data: Mapping[str, Any], decisions: Mapping[str, Any], attributes: Sequence[str]
) -> str:
    """Both labelers against the settled answers. Labels nobody disputed count as right, so
    the spot check is what says how far to trust that. Open boxes are left out."""
    now = datetime.now(UTC)
    boxes = {"tool": [0, 0], "agent": [0, 0]}  # kept, drawn
    labels = {w: {a: [0, 0, 0] for a in attributes} for w in boxes}  # right, given, wanted
    elements = 0
    for item in data["items"]:
        final = settle(item, decisions["answers"], decisions["overrides"], decisions["spot"], now)
        if final.status == "suggested":
            continue
        kept = final.status != "rejected"
        elements += kept
        disputes = {k.split("|")[1]: k.split("|") for k in item["asks"] if k.startswith("label|")}
        for who in ("tool", "agent") if item["who"] == "both" else (item["who"],):
            boxes[who][0] += kept
            boxes[who][1] += 1
            if not kept:
                continue
            own = item["box"]["labels"] if who == "tool" else item["labels"]
            for attribute in attributes:
                if attribute not in final.labels:
                    continue
                given = own.get(attribute)
                if attribute in disputes:
                    given = disputes[attribute][3 if who == "tool" else 2]
                score = labels[who][attribute]
                score[0] += given == final.labels[attribute]
                score[1] += given is not None
                score[2] += 1
    lines = ["| Measure | Tool | Agent |", "|---|---|---|"]
    found = [fraction(boxes[who][0], elements) for who in boxes]
    lines.append(f"| Elements found | {' | '.join(found)} |")
    lines.append(f"| Boxes worth keeping | {' | '.join(fraction(*b) for b in boxes.values())} |")
    for attribute in attributes:
        cells = []
        for who in boxes:
            right, given, wanted = labels[who][attribute]
            silent = f", {wanted - given} not labeled" if wanted > given else ""
            cells.append(fraction(right, given) + silent)
        lines.append(f"| {attribute} right | {' | '.join(cells)} |")
    spot = list(decisions["spot"].values())
    lines += ["", f"Spot check: {fraction(spot.count('right'), len(spot))} right."]
    return "\n".join(lines)


def apply_decisions(
    data_dir: Path, review_dir: Path, decisions: Mapping[str, Any], target: str, taxonomy: Taxonomy
) -> dict[str, int]:
    """Write the settled boxes to project `target`. Refuses to replace existing pages."""
    data = json.loads((review_dir / "review.json").read_text(encoding="utf-8"))
    if decisions.get("review") != data["created_at"]:
        raise ValueError("these decisions belong to another review")
    now = datetime.now(UTC)
    by_page: dict[str, list[Annotation]] = defaultdict(list)
    for item in data["items"]:
        by_page[item["page"]].append(
            settle(item, decisions["answers"], decisions["overrides"], decisions["spot"], now)
        )
    for page_id in by_page:
        if (page_dir(data_dir, target, page_id) / "annotations.json").exists():
            raise ValueError(f"{target!r} already has {page_id}. Choose another project name.")
    ensure_project(data_dir, target, sources=[f"review of {data['source']}"])
    store = PageStore(data_dir, taxonomy)
    counts: dict[str, int] = defaultdict(int)
    for page_id, boxes in by_page.items():
        src, dst = page_dir(data_dir, data["source"], page_id), page_dir(data_dir, target, page_id)
        dst.mkdir(parents=True, exist_ok=True)
        for name in ("page.png", "meta.json", "dom.json"):
            shutil.copyfile(src / name, dst / name)
        loaded = store.load(target, page_id)
        store.save(
            target,
            page_id,
            loaded.page.model_copy(update={"annotations": boxes}),
            if_match=loaded.etag,
        )
        for box in boxes:
            counts[box.status] += 1
    return dict(counts)
