"""Tools for a vision agent that labels pages from the screenshot alone (roadmap 4.2b).

The agent (`.claude/agents/page-labeler.md`) is a second opinion on the DOM suggester, so it
must not see the suggester's input or output. `prepare` copies only the screenshot and basic
page info into a separate project. `render_view` shows part of the page with rulers in page
pixels, and `submit` turns the agent's `labels.json` into a normal `annotations.json`
(`source: llm`, `status: suggested`).
"""

import json
import shutil
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from PIL import Image, ImageChops, ImageDraw
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from annotool.ids import new_ulid
from annotool.images import image_size
from annotool.models import Annotation, PageFile, PageInfo, TaxonomyRef
from annotool.project import ensure_project, page_dir, write_json_atomic
from annotool.taxonomy import Taxonomy

LABELS_NAME = "labels.json"
SURE = {"high": 0.9, "medium": 0.6, "low": 0.3}
BLIND_META = ("page_id", "url", "title", "category", "image", "width", "height", "viewport",
              "captured_at")  # fmt: skip

Box = tuple[float, float, float, float]


class AgentBox(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bbox: Box
    labels: dict[str, str]
    name: str = ""  # a few words so a person can recognise the element
    sure: Literal["high", "medium", "low"] = "high"
    note: str | None = None


class AgentLabels(BaseModel):
    model_config = ConfigDict(extra="forbid")

    boxes: list[AgentBox] = Field(min_length=1)


class InvalidLabels(ValueError):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("\n".join(errors))


# ── Blind copies ──


def prepare(data_dir: Path, source: str, page_ids: Sequence[str], target: str) -> list[Path]:
    """Copy the screenshot and basic info, never dom.json or annotations.json."""
    if source == target:
        raise ValueError("the blind project must be a different one")
    ensure_project(data_dir, target, sources=[f"blind copy of {source}"])
    folders = []
    for page_id in page_ids:
        src, dst = page_dir(data_dir, source, page_id), page_dir(data_dir, target, page_id)
        if not (src / "page.png").exists():
            raise ValueError(f"no page.png for {page_id} in {source!r}")
        dst.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src / "page.png", dst / "page.png")
        meta = json.loads((src / "meta.json").read_text(encoding="utf-8"))
        write_json_atomic(dst / "meta.json", {k: meta[k] for k in BLIND_META if k in meta})
        folders.append(dst)
    return folders


# ── Looking at the page ──

RULER = 44


def render_view(
    image: Path, region: Box, scale: float = 2.0, boxes: Sequence[Box] = ()
) -> Image.Image:
    """Part of the page, enlarged, with rulers and a faint grid in page pixels.
    `boxes` are drawn numbered by their position in the list."""
    with Image.open(image) as img:
        x0, y0 = max(0, int(region[0])), max(0, int(region[1]))
        x1 = min(img.width, int(region[0] + region[2]))
        y1 = min(img.height, int(region[1] + region[3]))
        if x1 <= x0 or y1 <= y0:
            raise ValueError(f"region {region} is outside the {img.width}×{img.height} page")
        crop = img.convert("RGB").crop((x0, y0, x1, y1))
    crop = crop.resize((round(crop.width * scale), round(crop.height * scale)), Image.LANCZOS)
    grid = Image.new("RGBA", crop.size, (0, 0, 0, 0))
    g = ImageDraw.Draw(grid)
    out = Image.new("RGB", (crop.width + RULER, crop.height + RULER), "white")
    d = ImageDraw.Draw(out)
    for px in range((x0 + 49) // 50 * 50, x1, 50):
        at = (px - x0) * scale
        g.line([(at, 0), (at, crop.height)], fill=(255, 0, 160, 110 if px % 100 == 0 else 50))
        d.text((at + RULER, 14), str(px), fill="black", font_size=16, anchor="mt")
    for px in range((y0 + 49) // 50 * 50, y1, 50):
        at = (px - y0) * scale
        g.line([(0, at), (crop.width, at)], fill=(255, 0, 160, 110 if px % 100 == 0 else 50))
        d.text((RULER - 3, at + RULER), str(px), fill="black", font_size=16, anchor="rm")
    out.paste(Image.alpha_composite(crop.convert("RGBA"), grid).convert("RGB"), (RULER, RULER))
    for i, (x, y, w, h) in enumerate(boxes):
        if x > x1 or y > y1 or x + w < x0 or y + h < y0:
            continue
        a, b = (x - x0) * scale + RULER, (y - y0) * scale + RULER
        d.rectangle([a, b, a + w * scale, b + h * scale], outline="red", width=2)
        tag = d.textbbox((a, b), str(i), font_size=15, anchor="lb")
        d.rectangle(tag, fill="red")
        d.text((a, b), str(i), fill="white", font_size=15, anchor="lb")
    return out


# ── Tightening text boxes ──

INK = 48  # colour distance from the background that counts as ink
MAX_GROW = 8  # px
MAX_INK_SHARE = 0.6  # more than this is a photo or gradient, not text on a background


def tighten(img: Image.Image, box: Box) -> Box:
    """Fit a rough box to the text or icon in it: grow up to MAX_GROW px where the edge cuts
    through ink, then trim the empty margin. Returned unchanged on busy backgrounds: photos,
    or when a side is still cutting through ink after MAX_GROW px."""
    x, y, w, h = (round(v) for v in box)
    left, top = max(0, x - MAX_GROW), max(0, y - MAX_GROW)
    region = img.crop(
        (left, top, min(img.width, x + w + MAX_GROW), min(img.height, y + h + MAX_GROW))
    ).convert("RGB")
    l, t = max(0, x - left), max(0, y - top)  # noqa: E741
    r, b = min(region.width, l + w), min(region.height, t + h)
    if r - l < 2 or b - t < 2:
        return box
    inner = region.crop((l, t, r, b))
    colours = inner.getcolors(maxcolors=inner.width * inner.height)
    background = max(colours)[1]
    diff = ImageChops.difference(region, Image.new("RGB", region.size, background))
    red, green, blue = diff.split()
    mask = ImageChops.lighter(ImageChops.lighter(red, green), blue).point(
        lambda v: 255 if v > INK else 0
    )
    if mask.crop((l, t, r, b)).histogram()[255] > MAX_INK_SHARE * (r - l) * (b - t):
        return box

    def ink(*area: int) -> bool:
        return mask.crop(area).getbbox() is not None

    start = (l, t, r, b)
    for _ in range(MAX_GROW):
        if l > 0 and ink(l, t, l + 1, b) and ink(l - 1, t, l, b):
            l -= 1  # noqa: E741
        if r < mask.width and ink(r - 1, t, r, b) and ink(r, t, r + 1, b):
            r += 1
        if t > 0 and ink(l, t, r, t + 1) and ink(l, t - 1, r, t):
            t -= 1
        if b < mask.height and ink(l, b - 1, r, b) and ink(l, b, r, b + 1):
            b += 1
    if max(start[0] - l, start[1] - t, r - start[2], b - start[3]) >= MAX_GROW:
        return box
    found = mask.crop((l, t, r, b)).getbbox()
    if found is None or found[2] - found[0] < 3 or found[3] - found[1] < 3:
        return box
    return (
        float(left + l + found[0]),
        float(top + t + found[1]),
        float(found[2] - found[0]),
        float(found[3] - found[1]),
    )


def _has_own_surface(labels: dict[str, str]) -> bool:
    """Elements whose box is a painted area, not just the ink inside it."""
    return labels.get("Form") in ("Image", "Space") or labels.get("Function") in (
        "Button", "Text input", "Dropdown", "Tag",
    )  # fmt: skip


# ── Submitting ──


def parse_labels(raw: str, taxonomy: Taxonomy, width: int, height: int) -> AgentLabels:
    """Validate everything and report all problems at once, so they're fixed in one go."""
    try:
        parsed = AgentLabels.model_validate_json(raw)
    except ValidationError as exc:
        raise InvalidLabels(
            [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
        ) from exc
    allowed = {a.id: {o.value for o in a.options if o.is_active} for a in taxonomy.attributes}
    errors = []
    for i, box in enumerate(parsed.boxes):
        where = f"box {i} ({box.name or 'unnamed'})"
        x, y, w, h = box.bbox
        if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > width + 1 or y + h > height + 1:
            errors.append(f"{where}: bbox {list(box.bbox)} is not inside the {width}×{height} page")
        for attr in sorted(allowed.keys() - box.labels.keys()):
            errors.append(f"{where}: {attr} is missing")
        for attr, value in box.labels.items():
            if attr not in allowed:
                errors.append(f"{where}: unknown attribute {attr!r}")
            elif value not in allowed[attr]:
                errors.append(f"{where}: {attr} can't be {value!r}")
    if errors:
        raise InvalidLabels(errors)
    return parsed


def moved(before: Box, after: Box) -> float:
    """How far the edge that moved most went, in px."""
    (x, y, w, h), (a, b, c, d) = before, after
    return max(abs(x - a), abs(y - b), abs(x + w - a - c), abs(y + h - b - d))


def submit(folder: Path, taxonomy: Taxonomy, now: datetime | None = None) -> PageFile:
    """`labels.json` → `annotations.json` in the same page folder, boxes in the same order."""
    now = now or datetime.now(UTC)
    width, height = image_size(folder / "page.png")
    raw = (folder / LABELS_NAME).read_text(encoding="utf-8")
    parsed = parse_labels(raw, taxonomy, width, height)
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    annotations = []
    with Image.open(folder / "page.png") as img:
        rgb = img.convert("RGB")
    for box in parsed.boxes:
        x, y, w, h = box.bbox if _has_own_surface(box.labels) else tighten(rgb, box.bbox)
        annotations.append(
            Annotation(
                id=new_ulid(),
                kind="element",
                bbox=(x, y, min(w, width - x), min(h, height - y)),
                labels=box.labels,
                source="llm",
                status="suggested",
                label_sources=dict.fromkeys(box.labels, "llm"),
                confidence=dict.fromkeys(box.labels, SURE[box.sure]),
                note=box.note,
                created_at=now,
            )
        )
    page = PageFile(
        schema_version="1.0",
        taxonomy=TaxonomyRef(id=taxonomy.id, version=taxonomy.version),
        page=PageInfo(
            id=folder.name, url=meta.get("url"), image="page.png", width=width, height=height
        ),
        annotations=annotations,
    )
    write_json_atomic(folder / "annotations.json", page.to_json_dict())
    return page
