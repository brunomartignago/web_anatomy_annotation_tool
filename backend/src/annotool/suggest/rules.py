"""The rule suggester (roadmap 4.3): template sections from the page's layout.

It turns the theory in `web-ui.yaml › rules.sections` into section boxes, using dom.json:

1. Header and footer: landmark tags or roles, or wide boxes named "header" / "footer" at
   the very top or bottom of the page.
2. Content area: the left and right edges that most of the body is aligned to. All widths
   are measured against it, not against the page.
3. The body is split by walking down the DOM. Children stacked on top of each other are
   split further. Children side by side are a row:
   - each at least 20% of the content area, and no more than the taxonomy has columns for:
     Column 1, 2, …
   - a narrow first or last one beside wider ones: a Panel, or a Menu if at least half of
     its elements are links
   - anything else (small items, many items, a carousel, text on an image): one block,
     Column 0.
4. Blocks that follow each other with the same columns are joined.

`rules.sections.components` adds a Component to elements by section: links in the header
and footer are Menu.

Fixed boxes (cookie banners, chat buttons, dialogs) float over the layout and are ignored,
except for a bar at the top, which is part of the header.
Elements then get the label of the section their centre is in, or of the nearest one. A
section that a person drew or changed wins over a proposed one that overlaps it.
"""

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from itertools import pairwise

from annotool.capture.dom import DOM_NAME, DomElement, DomSnapshot
from annotool.models import Annotation
from annotool.suggest.base import MATCH_IOU, AddBox, LabelBox, Proposal, SuggestContext, iou
from annotool.suggest.dom import CONTROL_TAGS, MEDIA_TAGS
from annotool.taxonomy import Taxonomy

ATTRIBUTE = "Taxonomy"
MIN_SIZE = 6  # px; smaller content is noise
EDGE = 12  # px; edges this close are the same edge
HEADER_MAX = 200  # px; a bar without a header tag is at most this tall
BANNER_WIDTH = 0.6  # of the page; headers and footers are at least this wide
CONTENT_MIN, CONTENT_MAX = 0.4, 0.97  # of the page; wider containers are backgrounds
ROW_OVERLAP = 0.2  # of the shorter one; items overlapping less vertically are two rows
TALL = 800  # px; overlapping things taller than this are looked into, not closed
NEARBY = 100  # px; an element this close to a section belongs to it
PANEL_MIN_HEIGHT = 100  # px; anything shorter beside wide content is just an item
CAROUSEL = re.compile(r"carousel|slider|swiper|slick|slideshow", re.I)
CONFIDENCE = {"landmark": 0.85, "named": 0.75, "columns": 0.7, "panel": 0.6, "single": 0.6}

Rect = tuple[float, float, float, float]  # left, top, right, bottom


@dataclass
class Section:
    bbox: tuple[float, float, float, float]
    label: str
    confidence: float


@dataclass
class _Block:
    """One full-width slice of the body: its cells from left to right."""

    cells: list[Rect]
    labels: list[str]
    confidence: float

    @property
    def top(self) -> float:
        return min(c[1] for c in self.cells)


@dataclass
class _Node:
    el: DomElement
    rect: Rect  # around all the content in it
    children: list["_Node"] = field(default_factory=list)
    own: Rect | None = None  # its own text, media or background
    items: int = 0  # elements in it
    links: int = 0


def _union(rects: Iterable[Rect]) -> Rect:
    rects = list(rects)
    return (
        min(r[0] for r in rects),
        min(r[1] for r in rects),
        max(r[2] for r in rects),
        max(r[3] for r in rects),
    )


def _rect(el: DomElement) -> Rect:
    x, y, w, h = el.bbox
    return (x, y, x + w, y + h)


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def _is_button(el: DomElement) -> bool:
    return el.tag == "button" or el.role == "button"


def _name(el: DomElement) -> str:
    return " ".join([el.tag, el.id or "", *(el.classes or [])])


def section_of(bbox: Sequence[float], sections: Sequence[tuple]) -> tuple | None:
    """The section (a tuple starting with its bbox) that a box's centre is in: the smallest
    one, or else the nearest one within NEARBY px."""
    cx, cy = bbox[0] + bbox[2] / 2, bbox[1] + bbox[3] / 2

    def distance(section: tuple) -> float:
        x, y, w, h = section[0]
        return max(x - cx, cx - (x + w), y - cy, cy - (y + h), 0.0)

    near = [s for s in sections if distance(s) <= NEARBY]
    return min(near, key=lambda s: (distance(s), s[0][2] * s[0][3]), default=None)


class RuleSuggester:
    id = "rule"

    def __init__(self, rules: dict, active: set[str]):
        self.active = active
        self.panel_max = float(rules.get("panel_max_width_ratio", 0.2))
        self.column_min = float(rules.get("column_min_width_ratio", 0.2))
        self.menu_links = float(rules.get("menu_min_link_ratio", 0.5))
        self.components = list(rules.get("components") or [])
        limit = int(rules.get("max_columns", 4))
        # Only as many columns as the taxonomy has active values for.
        self.max_columns = next((n for n in range(limit) if f"Column {n + 1}" not in active), limit)

    @classmethod
    def from_taxonomy(cls, taxonomy: Taxonomy) -> "RuleSuggester":
        attribute = next((a for a in taxonomy.attributes if a.id == ATTRIBUTE), None)
        active = {o.value for o in attribute.options if o.is_active} if attribute else set()
        return cls(dict((taxonomy.rules or {}).get("sections") or {}), active)

    # ── Suggester protocol ──

    def suggest(self, context: SuggestContext) -> Sequence[Proposal]:
        path = context.folder / DOM_NAME if context.folder else None
        if path is None or not path.exists() or not self.active:
            return []
        snapshot = DomSnapshot.model_validate_json(path.read_text(encoding="utf-8"))
        boxes = context.page.annotations
        existing = [b for b in boxes if b.kind == "section"]

        proposals: list[Proposal] = []
        labelers: list[tuple[tuple[float, ...], str, float]] = [
            (b.bbox, b.labels[ATTRIBUTE], 1.0)
            for b in existing
            if b.status != "rejected" and ATTRIBUTE in b.labels
        ]
        for section in self.sections(snapshot):
            if any(self._taken(b, section) for b in existing):
                continue
            labels, confidence = {ATTRIBUTE: section.label}, {ATTRIBUTE: section.confidence}
            proposals.append(
                AddBox(section.bbox, kind="section", labels=labels, confidence=confidence)
            )
            labelers.append((section.bbox, section.label, section.confidence))

        for box in boxes:
            if box.kind != "element" or box.status == "rejected":
                continue
            found = section_of(box.bbox, labelers)
            if found:
                _, label, confidence = found
                proposals.append(LabelBox(box.id, {ATTRIBUTE: label}, {ATTRIBUTE: confidence}))
                for rule in self.components:
                    if label in rule["in"] and box.labels.get("Function") == rule["Function"]:
                        proposals.append(
                            LabelBox(
                                box.id,
                                {"Component": rule["value"]},
                                {"Component": float(rule["confidence"])},
                            )
                        )
        return proposals

    @staticmethod
    def _taken(box: Annotation, section: Section) -> bool:
        """True if this existing section already covers the proposed one's place."""
        if iou(box.bbox, section.bbox) >= MATCH_IOU:
            return box.status == "rejected"  # otherwise `merge` matches them
        if box.status == "rejected":
            return False
        (ax, ay, aw, ah), (bx, by, bw, bh) = box.bbox, section.bbox
        shared = _overlap(ax, ax + aw, bx, bx + bw) * _overlap(ay, ay + ah, by, by + bh)
        return shared > 0.5 * min(aw * ah, bw * bh)

    # ── The work ──

    def sections(self, snapshot: DomSnapshot) -> list[Section]:
        width, height = snapshot.page.width, snapshot.page.height
        root = self._tree(snapshot)
        if root is None:
            return []
        content = [n for n in self._walk(root) if n.own]
        head_end, head_conf = self._header(root, width, snapshot.viewport.height)
        foot_start, foot_conf = self._footer(root, width, height)

        def middle(r: Rect) -> float:
            return (r[1] + r[3]) / 2

        found: list[Section] = []
        head = [n.own for n in content if middle(n.own) < head_end]
        foot = [n.own for n in content if middle(n.own) >= foot_start]
        if head:
            found.append(self._section(_union(head), "Header", head_conf))

        left, right = self._content_area(root, width, head_end, foot_start)
        blocks: list[_Block] = []
        body = self._prune(root, head_end, foot_start)
        if body is not None:
            self._split(body, left, right, width, blocks)
        blocks.sort(key=lambda b: b.top)
        for block in self._join(blocks):
            for cell, label in zip(block.cells, block.labels, strict=True):
                found.append(self._section(cell, label, block.confidence))
        if foot:
            found.append(self._section(_union(foot), "Footer", foot_conf))
        return [s for s in found if s.label in self.active and min(s.bbox[2:]) >= MIN_SIZE]

    @staticmethod
    def _section(r: Rect, label: str, confidence: float) -> Section:
        x, y = round(r[0], 1), round(r[1], 1)
        return Section((x, y, round(r[2] - x, 1), round(r[3] - y, 1)), label, confidence)

    @staticmethod
    def _walk(node: _Node) -> Iterable[_Node]:
        yield node
        for child in node.children:
            yield from RuleSuggester._walk(child)

    def _tree(self, snapshot: DomSnapshot) -> _Node | None:
        """The visible content as a tree, without floating boxes and empty containers."""
        width, height = snapshot.page.width, snapshot.page.height
        kids: dict[int | None, list[DomElement]] = defaultdict(list)
        known = {e.i for e in snapshot.elements}
        for e in snapshot.elements:
            kids[e.parent if e.parent in known else None].append(e)

        def build(e: DomElement) -> _Node | None:
            if e.position == "fixed" and not self._is_top_bar(e, width, snapshot.viewport.height):
                return None  # floats over the page
            children = [n for k in kids[e.i] if (n := build(k)) is not None]
            box = None
            if max(e.bbox[2:]) < MIN_SIZE:
                pass  # hidden text for screen readers
            elif e.text_len > 0 and e.text_bbox:
                box = e.text_bbox
            elif e.tag in MEDIA_TAGS or e.tag in CONTROL_TAGS or (e.bg_image and not children):
                box = e.bbox
            own = None
            if box is not None and box[2] >= MIN_SIZE and box[3] >= MIN_SIZE:
                x, y, w, h = box
                own = (max(0.0, x), max(0.0, y), min(width, x + w), min(height, y + h))
                if own[2] - own[0] < MIN_SIZE or own[3] - own[1] < MIN_SIZE:
                    own = None
            if own is None and not children:
                return None
            rect = _union([c.rect for c in children] + ([own] if own else []))
            node = _Node(e, rect, children, own)
            node.items = (own is not None) + sum(c.items for c in children)
            node.links = node.items if e.href else sum(c.links for c in children)
            return node

        roots = [n for e in kids[None] if (n := build(e)) is not None]
        if not roots:
            return None
        if len(roots) == 1:
            return roots[0]
        return _Node(roots[0].el, _union(r.rect for r in roots), roots)

    @staticmethod
    def _is_top_bar(e: DomElement, width: float, screen: float) -> bool:
        _, y, w, h = e.bbox
        return e.position == "fixed" and y <= EDGE and w >= BANNER_WIDTH * width and h < screen / 4

    def _header(self, root: _Node, width: float, screen: float) -> tuple[float, float]:
        """Where the header ends, and how sure that is."""
        landmarks, named = [], []
        for node in self._walk(root):
            x, y, w, h = node.el.bbox
            if y > 0.5 * screen or w < BANNER_WIDTH * width:
                continue
            if node.el.tag == "header" or node.el.role == "banner":
                if h <= 0.5 * screen:
                    landmarks.append((y, y + h))
            elif h <= HEADER_MAX and (
                node.el.tag == "nav"
                or re.search("header|masthead", _name(node.el), re.I)
                or self._is_top_bar(node.el, width, screen)
            ):
                named.append((y, y + h))
        end = max((e for _, e in landmarks), default=0.0)
        for top, bottom in sorted(named):  # bars that continue it, or start at the page top
            if top <= max(end, 4 * EDGE) + EDGE:
                end = max(end, bottom)
        return end, CONFIDENCE["landmark" if landmarks else "named"]

    def _footer(self, root: _Node, width: float, height: float) -> tuple[float, float]:
        """Where the footer starts, and how sure that is."""
        best = (float("inf"), 0.0)
        for node in self._walk(root):
            x, y, w, h = node.el.bbox
            if w < BANNER_WIDTH * width or y < 0.3 * height or y + h < 0.93 * height:
                continue
            landmark = node.el.tag == "footer" or node.el.role == "contentinfo"
            if (landmark or re.search("footer", _name(node.el), re.I)) and y < best[0]:
                best = (y, CONFIDENCE["landmark" if landmark else "named"])
        return best

    def _prune(self, node: _Node, top: float, bottom: float) -> _Node | None:
        """The part of the tree between the header and the footer."""

        def inside(r: Rect) -> bool:
            return top <= (r[1] + r[3]) / 2 < bottom

        children = [c for k in node.children if (c := self._prune(k, top, bottom)) is not None]
        own = node.own if node.own and inside(node.own) else None
        if own is None and not children:
            return None
        pruned = _Node(
            node.el, _union([c.rect for c in children] + ([own] if own else [])), children, own
        )
        pruned.items = (own is not None) + sum(c.items for c in children)
        pruned.links = pruned.items if node.el.href else sum(c.links for c in children)
        return pruned

    def _content_area(
        self, root: _Node, width: float, top: float, bottom: float
    ) -> tuple[float, float]:
        """The pair of edges with the most page height aligned to it."""
        weight: dict[tuple[int, int], float] = defaultdict(float)
        spans: dict[tuple[int, int], list[tuple[float, float]]] = defaultdict(list)
        for node in self._walk(root):
            x, y, w, h = node.el.bbox
            share = _overlap(y, y + h, top, bottom)
            if share <= 0 or not CONTENT_MIN * width <= w <= CONTENT_MAX * width:
                continue
            if abs((x + w / 2) - width / 2) > 0.1 * width:
                continue  # half of a two-column row, not the whole body
            spans[(round(x / EDGE), round((x + w) / EDGE))].append((max(y, top), y + h))
        for edges, ranges in spans.items():
            end = float("-inf")
            for start, stop in sorted(ranges):  # nested containers count once
                weight[edges] += max(0.0, stop - max(start, end))
                end = max(end, stop)
        if weight:
            left, right = max(weight, key=lambda e: (weight[e], e[1] - e[0]))
            return left * EDGE, right * EDGE
        own = [
            n.own for n in self._walk(root)
            if n.own and top <= n.own[1] < bottom and n.own[2] - n.own[0] < CONTENT_MAX * width
        ]  # fmt: skip
        if not own:
            return 0.0, width
        return min(r[0] for r in own), max(r[2] for r in own)

    # ── Splitting the body ──

    def _split(
        self, node: _Node, left: float, right: float, page_width: float, out: list[_Block]
    ) -> None:
        def single(r: Rect) -> None:
            out.append(_Block([r], ["Column 0"], CONFIDENCE["single"]))

        if not node.children or self._is_carousel(node, page_width):
            return single(node.rect)
        if node.own is not None:
            # A background or text of its own: the things on it are one block with it.
            return single(node.rect)

        for row in self._rows(node.children, page_width):
            if len(row) == 1:
                self._split(row[0], left, right, page_width, out)
                continue
            flow = [n for n in row if n.el.position not in ("absolute", "fixed")]
            placed = [n for n in row if n not in flow]
            arrows = any(_is_button(m.el) for n in placed for m in self._walk(n))
            if len(flow) == 1 and flow[0].children and not arrows:
                # Pieces placed on one container, such as an arrow or a background: they
                # belong to its block, but don't hide the columns in it.
                inner: list[_Block] = []
                self._split(flow[0], left, right, page_width, inner)
                if any(len(b.cells) > 1 for b in inner):
                    out.extend(inner)
                else:
                    single(_union(n.rect for n in row))
                continue
            cells = self._cells(row)
            block = self._columns(cells, left, right) if len(cells) > 1 else None
            tall = max(n.rect[3] for n in row) - min(n.rect[1] for n in row) > TALL
            if block is not None:
                out.append(block)
            elif len(cells) == 1 and tall:  # one odd overlap must not hide a page's layout
                for n in row:
                    self._split(n, left, right, page_width, out)
            else:
                single(_union(n.rect for n in row))

    def _is_carousel(self, node: _Node, page_width: float) -> bool:
        """Called one, and with a sign that it moves: a slide that is cut off, or buttons."""
        if not CAROUSEL.search(_name(node.el)) or self._is_grid(node, page_width):
            return False

        def is_cut(n: _Node, siblings: list[_Node]) -> bool:
            widest = max(s.el.bbox[2] for s in siblings)
            return n.el.clipped and n.el.bbox[2] < 0.9 * widest

        return any(
            _is_button(n.el) or any(is_cut(c, n.children) for c in n.children)
            for n in self._walk(node)
        )

    def _is_grid(self, node: _Node, page_width: float) -> bool:
        """Two or more rows of side-by-side items don't scroll sideways."""
        while len(node.children) == 1:
            node = node.children[0]
        rows = [r for r in self._rows(node.children, page_width) if len(self._cells(r)) > 1]
        return len(rows) > 1

    @staticmethod
    def _rows(nodes: list[_Node], page_width: float) -> list[list[_Node]]:
        """Nodes whose vertical ranges overlap are in the same row. A page-wide background
        belongs to the first row on it, but doesn't join the rows that follow."""
        rows: list[list[_Node]] = []

        def extent(node: _Node) -> tuple[float, float]:
            """Its layout box: content can spill out of it, like a closed menu's items."""
            _, y, _, h = node.el.bbox
            fits = h >= MIN_SIZE and _overlap(y, y + h, node.rect[1], node.rect[3]) > 0
            return (y, y + h) if fits else (node.rect[1], node.rect[3])

        flow = [n for n in nodes if n.el.position not in ("absolute", "fixed")]
        placed = [n for n in nodes if n.el.position in ("absolute", "fixed")]
        if not flow:
            flow, placed = nodes, []

        top = bottom = float("-inf")
        behind: _Node | None = None  # a background still waiting for its first row
        for node in sorted(flow, key=lambda n: extent(n)[0]):
            y0, y1 = extent(node)
            wide = node.rect[2] - node.rect[0] >= CONTENT_MAX * page_width
            leaf = node
            while len(leaf.children) == 1 and leaf.own is None:
                leaf = leaf.children[0]
            if wide and leaf.own is not None and not leaf.children and leaf.el.text_len == 0:
                if behind is not None and y0 < behind.rect[3] - EDGE:
                    rows[-1].append(node)  # layers of the same background
                else:
                    rows.append([node])
                    behind, top, bottom = node, y0, y1
                continue
            if behind is not None and y0 < behind.rect[3] - EDGE:
                rows[-1].append(node)
                behind, top, bottom = None, y0, y1
                continue
            behind = None
            shorter = min(bottom - top, y1 - y0)
            if rows and bottom - y0 > max(EDGE, ROW_OVERLAP * shorter):
                rows[-1].append(node)
                bottom = max(bottom, y1)
            else:
                rows.append([node])
                top, bottom = y0, y1

        # Pieces placed on top of the layout go with the row they cover most.
        ranges = [(min(extent(n)[0] for n in r), max(extent(n)[1] for n in r)) for r in rows]
        for node in placed:
            y0, y1 = extent(node)
            shared = [_overlap(y0, y1, a, b) for a, b in ranges]
            best = max(range(len(rows)), key=shared.__getitem__)
            if shared[best] > 0:
                rows[best].append(node)
            else:
                rows.append([node])
                ranges.append((y0, y1))
        return rows

    @staticmethod
    def _cells(row: list[_Node]) -> list[list[_Node]]:
        """Nodes whose horizontal ranges overlap are in the same cell."""
        cells: list[list[_Node]] = []
        edge = float("-inf")
        for node in sorted(row, key=lambda n: n.rect[0]):
            if cells and node.rect[0] < edge - EDGE:
                cells[-1].append(node)
                edge = max(edge, node.rect[2])
            else:
                cells.append([node])
                edge = node.rect[2]
        return cells

    def _columns(self, cells: list[list[_Node]], left: float, right: float) -> _Block | None:
        area = max(1.0, right - left)
        rects = [_union(n.rect for n in cell) for cell in cells]
        only_buttons = [all(self._buttons(n) for n in cell) for cell in cells]
        if any(only_buttons) and not all(only_buttons):
            return None  # a text and its button are one banner

        # Widths come from the columns' own boxes, or from the content if those overlap.
        # A column goes up to the start of the next one, so it includes the gap.
        spans = [
            (
                min(n.el.bbox[0] for n in cell),
                max(n.el.bbox[0] + n.el.bbox[2] for n in cell),
            )
            for cell in cells
        ]
        if any(a[1] > b[0] + EDGE for a, b in pairwise(spans)):
            spans = [(r[0], r[2]) for r in rects]
            spans[-1] = (spans[-1][0], max(spans[-1][1], right))
        else:  # the whole column, such as a photo tile with only its text captured
            rects = [
                _union([r, *(_rect(n.el) for n in cell)])
                for r, cell in zip(rects, cells, strict=True)
            ]
        starts = [s for s, _ in spans]
        gaps = [max(0.0, b[0] - a[1]) for a, b in pairwise(spans)]
        ends = [*starts[1:], spans[-1][1] + sum(gaps) / len(gaps)]  # the last has one too
        shares = [(e - s) / area for s, e in zip(starts, ends, strict=True)]

        def is_panel(i: int) -> bool:
            r = rects[i]
            return r[3] - r[1] >= PANEL_MIN_HEIGHT and sum(n.items for n in cells[i]) > 1

        first, last = 0, len(cells)
        labels: dict[int, str] = {}
        if shares[0] < self.panel_max:
            if not is_panel(0):
                return None
            labels[0] = self._panel("Left", cells[0])
            first = 1
        if last - first > 1 and shares[-1] < self.panel_max:
            if not is_panel(last - 1):
                return None
            labels[last - 1] = self._panel("Right", cells[-1])
            last -= 1
        middle = range(first, last)
        if any(shares[i] < self.column_min for i in middle):
            return None
        if len(middle) > self.max_columns:
            return None
        if len(middle) == 1:
            labels[first] = "Column 0"
        else:
            labels.update({i: f"Column {n}" for n, i in enumerate(middle, 1)})
        confidence = CONFIDENCE["panel" if first or last < len(cells) else "columns"]
        return _Block(rects, [labels[i] for i in range(len(cells))], confidence)

    @staticmethod
    def _buttons(node: _Node) -> bool:
        while len(node.children) == 1 and not _is_button(node.el):
            node = node.children[0]
        return _is_button(node.el)

    def _panel(self, side: str, cell: list[_Node]) -> str:
        items, links = sum(n.items for n in cell), sum(n.links for n in cell)
        return f"{side} {'Menu' if links >= self.menu_links * items else 'Panel'}"

    @staticmethod
    def _join(blocks: list[_Block]) -> list[_Block]:
        """Join blocks that follow each other with the same columns."""
        joined: list[_Block] = []
        for block in blocks:
            last = joined[-1] if joined else None
            same = last is not None and last.labels == block.labels
            if same and len(block.cells) > 1:
                same = all(
                    abs(a[0] - b[0]) <= 2 * EDGE
                    for a, b in zip(last.cells, block.cells, strict=True)
                )
            if same:
                last.cells = [_union(pair) for pair in zip(last.cells, block.cells, strict=True)]
                last.confidence = min(last.confidence, block.confidence)
            else:
                joined.append(_Block(list(block.cells), block.labels, block.confidence))
        return joined
