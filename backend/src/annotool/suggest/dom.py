"""The DOM suggester (roadmap 4.2): boxes and labels from a captured page's dom.json.

Which elements become boxes: media (img, picture, video, canvas, svg, iframe), form
controls, links, elements with their own text, elements with an interactive or heading
role, and leaf elements painted with a background image.

Noise removal:
- A chain of wrappers that each have one child with the same box (IoU ≥ WRAPPER_IOU)
  becomes one box: the deepest element in it, with every member's hints. So
  `a > picture > img` is one "Image · Link" box.
- A wrapper with exactly one box inside passes its own hints down to it, so the link in
  `<h2><a>…</a></h2>` gets Heading (0.95 beats Link's 0.85).
- One box per element (`_untangle`). A simple element, such as a button with a text and an
  icon in it, keeps its outer box and drops the pieces. A group, such as a link around a
  picture and a caption or a name and a description, keeps the parts and drops the outer
  box. Links and other words inside a sentence belong to the sentence's box. Empty links
  stretched over other boxes, and labels or icons lying on a form control, are dropped.
- Boxes under MIN_SIZE px, and boxes fully covered by a fixed or sticky overlay that isn't
  their ancestor (a cookie banner over the first screen), are dropped.

Labels come from `web-ui.yaml › rules.dom_hints`. For attributes that inherit from their
parent (Component, Template section), the rules are matched against the element's
ancestors and the nearest match wins; for the others (Form, Function) against the element
itself, the first matching rule in YAML order. When several hints meet in one box, the most
confident one wins. `defaults` fills an attribute no rule matched.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from annotool.capture.dom import DOM_NAME, DomElement, DomSnapshot
from annotool.models import DomRef
from annotool.suggest.base import AddBox, Proposal, SuggestContext, iou
from annotool.suggest.selectors import Selector, compile_selector, uncaptured_attributes
from annotool.taxonomy import Taxonomy

MIN_SIZE = 6  # px; smaller boxes are noise
WRAPPER_IOU = 0.9  # a single child this close to its parent's box is the same box
ICON_SIZE = 48  # px; media whose short side is up to this is an icon, not a picture
TILE_SIZE = 100  # px; a link painted with a background image this big is a photo tile
STRIP_SHARE = 0.8  # of the page width; a wider "button" is a strip with things on it
OVERLAY_MAX_VIEWPORT_SHARE = 0.5  # bigger fixed layers are backdrops, not covers

MEDIA_TAGS = {"img", "picture", "video", "canvas", "svg", "iframe"}
CONTROL_TAGS = {"input", "select", "textarea", "button"}
INTERACTIVE_TAGS = CONTROL_TAGS | {"a", "label"}
INTERACTIVE_ROLES = {
    "button", "link", "checkbox", "radio", "tab", "menuitem", "combobox", "switch",
    "textbox", "searchbox", "option",
}  # fmt: skip
ELEMENT_ROLES = INTERACTIVE_ROLES | {"heading", "img"}
TEXT_NODE = "text_node"  # pseudo-selector: the element has its own text


def _contains(outer: Sequence[float], inner: Sequence[float], slack: float = 2) -> bool:
    ox, oy, ow, oh = outer
    x, y, w, h = inner
    return (
        x >= ox - slack
        and y >= oy - slack
        and x + w <= ox + ow + slack
        and y + h <= oy + oh + slack
    )


@dataclass(frozen=True)
class _Rule:
    selector: Selector | None  # None for text_node
    value: str
    confidence: float
    max_size_px: float | None = None

    def matches(self, el: DomElement, by_index: dict[int, DomElement]) -> bool:
        if self.max_size_px is not None:
            _, _, w, h = el.bbox
            if w > self.max_size_px or h > self.max_size_px:
                return False
        if self.selector is None:
            return el.text_len > 0
        return self.selector.matches(el, by_index)


@dataclass
class _Hints:
    """Best value per attribute, with its confidence."""

    best: dict[str, tuple[str, float]] = field(default_factory=dict)

    def add(self, attr: str, value: str, confidence: float) -> None:
        if attr not in self.best or confidence > self.best[attr][1]:
            self.best[attr] = (value, confidence)

    def update(self, other: "_Hints") -> None:
        for attr, (value, confidence) in other.best.items():
            self.add(attr, value, confidence)


def _parse_rules(entries: Any, attr: str) -> list[_Rule]:
    rules = []
    for entry in entries or []:
        match = str(entry["match"])
        rules.append(
            _Rule(
                selector=None if match == TEXT_NODE else compile_selector(match),
                value=str(entry["value"]),
                confidence=float(entry.get("confidence", 0.5)),
                max_size_px=entry.get("max_size_px"),
            )
        )
    return rules


class DomSuggester:
    id = "dom"

    def __init__(
        self,
        own: dict[str, list[_Rule]],
        ancestor: dict[str, list[_Rule]],
        defaults: dict[str, tuple[str, float]],
        uncaptured: list[str],
    ):
        self.own = own
        self.ancestor = ancestor
        self.defaults = defaults
        self.uncaptured = uncaptured  # hint attributes dom.json doesn't record

    @classmethod
    def from_taxonomy(cls, taxonomy: Taxonomy) -> "DomSuggester":
        hints = dict((taxonomy.rules or {}).get("dom_hints") or {})
        raw_defaults = hints.pop("defaults", None) or {}
        inherited = {a.id for a in taxonomy.attributes if a.inherit_from_parent}
        own, ancestor = {}, {}
        selectors = []
        for attr, entries in hints.items():
            rules = _parse_rules(entries, attr)
            (ancestor if attr in inherited else own)[attr] = rules
            selectors += [str(e["match"]) for e in entries or [] if e["match"] != TEXT_NODE]
        defaults = {
            attr: (str(d["value"]), float(d.get("confidence", 0.3)))
            for attr, d in raw_defaults.items()
        }
        return cls(own, ancestor, defaults, uncaptured_attributes(selectors))

    # ── Suggester protocol ──

    def suggest(self, context: SuggestContext) -> Sequence[Proposal]:
        if context.folder is None or not (context.folder / DOM_NAME).exists():
            return []
        snapshot = DomSnapshot.model_validate_json(
            (context.folder / DOM_NAME).read_text(encoding="utf-8")
        )
        return self.proposals(snapshot, context.page.page.width, context.page.page.height)

    # ── The work ──

    def proposals(self, snapshot: DomSnapshot, width: float, height: float) -> list[AddBox]:
        els = snapshot.elements
        by_index = {e.i: e for e in els}
        children: dict[int, list[int]] = defaultdict(list)
        for e in els:
            if e.parent is not None and e.parent in by_index:
                children[e.parent].append(e.i)

        def is_element(e: DomElement) -> bool:
            if e.tag in ("html", "body"):
                return False
            return (
                e.tag in MEDIA_TAGS
                or e.tag in CONTROL_TAGS
                or e.text_len > 0
                or e.href
                or e.role in ELEMENT_ROLES
                or (e.bg_image and not children[e.i])
            )

        # Elements are in document order (parents before children), so walking backwards
        # sees children first. rep: the deepest element of a same-box wrapper chain.
        rep: dict[int, int] = {}
        for e in reversed(els):
            kids = children[e.i]
            same = len(kids) == 1 and iou(e.bbox, by_index[kids[0]].bbox) >= WRAPPER_IOU
            rep[e.i] = rep[kids[0]] if same else e.i
        chains: dict[int, list[int]] = defaultdict(list)
        for e in els:
            chains[rep[e.i]].append(e.i)

        # One box per chain with an element in it, anchored on its deepest element.
        boxes: dict[int, list[int]] = {}
        for members in chains.values():
            found = [m for m in members if is_element(by_index[m])]
            if found:
                boxes[max(found)] = members
        member_of = {m: anchor for anchor, members in boxes.items() for m in members}

        hints: dict[int, _Hints] = {}
        for anchor, members in boxes.items():
            hints[anchor] = _Hints()
            for m in members:
                hints[anchor].update(self._own_hints(by_index[m], by_index))

        # A wrapper with exactly one box inside passes its hints down to it.
        count: dict[int, int] = {}
        sole: dict[int, int | None] = {}
        for e in reversed(els):
            n = 1 if e.i in boxes else 0
            only = e.i if e.i in boxes else None
            for k in children[e.i]:
                n += count[k]
                if count[k] == 1:
                    only = sole[k]
            count[e.i] = n
            sole[e.i] = only if n == 1 else None
        for e in els:
            if e.i not in member_of and count[e.i] == 1 and sole[e.i] is not None:
                wrapper = self._own_hints(e, by_index)
                if wrapper.best:
                    hints[sole[e.i]].update(wrapper)

        self._untangle(boxes, hints, by_index, width)

        overlays = self._overlays(snapshot, els)
        result = []
        for anchor, members in sorted(boxes.items()):
            el = by_index[anchor]
            bbox = self._box(el, [by_index[m] for m in members], width, height)
            if bbox is None or self._covered(el, bbox, overlays, by_index):
                continue
            labels = hints[anchor]
            for attr, rules in self.ancestor.items():
                found = self._nearest(el, rules, by_index)
                if found is not None:
                    labels.add(attr, *found)
            for attr, (value, confidence) in self.defaults.items():
                if attr not in labels.best:
                    labels.add(attr, value, confidence)
            result.append(
                AddBox(
                    bbox=bbox,
                    kind="element",
                    labels={a: v for a, (v, _) in labels.best.items()},
                    confidence={a: c for a, (_, c) in labels.best.items()},
                    dom=DomRef(index=el.i, tag=el.tag, role=el.role),
                )
            )
        return result

    @staticmethod
    def _untangle(
        boxes: dict[int, list[int]],
        hints: dict[int, _Hints],
        by_index: dict[int, DomElement],
        page_width: float,
    ) -> None:
        """Leave one box per element: remove the pieces of simple elements, the outer box of
        groups, and words inside a sentence. Labels move to the box that stays."""

        def outer_boxes(anchor: int):
            """The boxes around this one, nearest first."""
            node = by_index[anchor].parent
            seen = {anchor}
            while node is not None and node in by_index:
                owner = member_of.get(node)
                if owner is not None and owner not in seen:
                    seen.add(owner)
                    yield owner
                node = by_index[node].parent

        def is_icon(el: DomElement) -> bool:
            return el.tag in MEDIA_TAGS and min(el.bbox[2:]) <= ICON_SIZE

        def is_picture(el: DomElement) -> bool:
            return (el.tag in MEDIA_TAGS or el.bg_image) and min(el.bbox[2:]) > ICON_SIZE

        def is_heading(anchor: int) -> bool:
            return hints[anchor].best.get("Function", ("", 0))[0] == "Heading"

        def is_apart(icon: int, text: int) -> bool:
            """An arrow at the far end of a title is an element of its own."""
            x, _, w, _ = by_index[icon].bbox
            tx, _, tw, _ = by_index[text].text_bbox or by_index[text].bbox
            return max(x - (tx + tw), tx - (x + w)) > ICON_SIZE

        member_of = {m: anchor for anchor, members in boxes.items() for m in members}
        inside: dict[int, list[int]] = defaultdict(list)
        for anchor in boxes:
            for outer in outer_boxes(anchor):
                inside[outer].append(anchor)

        # Words in a sentence: text within the area of the text around it.
        dropped: set[int] = set()
        for outer, inner in inside.items():
            area = by_index[outer].text_bbox
            if area is None:
                continue
            for anchor in inner:
                el = by_index[anchor]
                if el.text_bbox is not None and _contains(area, el.text_bbox):
                    dropped.add(anchor)

        for outer in sorted(inside):  # parents come before children
            members = [by_index[m] for m in boxes[outer]]
            if outer in dropped or not any(
                m.tag in INTERACTIVE_TAGS or m.href or m.role in INTERACTIVE_ROLES for m in members
            ):
                continue
            parts = [a for a in inside[outer] if a not in dropped]
            texts = [a for a in parts if by_index[a].text_len > 0]
            if by_index[outer].text_len > 0:
                texts.append(outer)
            pictures = [a for a in parts if is_picture(by_index[a])]
            icons = [a for a in parts if is_icon(by_index[a])]
            is_control = any(m.tag in CONTROL_TAGS for m in members)
            if (
                not is_control
                and texts
                and any(m.bg_image and min(m.bbox[2:]) >= TILE_SIZE for m in members)
            ):
                continue  # a photo tile with text on it: the photo and the texts all count
            is_group = (
                (pictures and texts)
                or (len(texts) > 1 and any(map(is_heading, texts)))
                or (not is_control and any(is_apart(i, t) for i in icons for t in texts))
                or (parts and by_index[outer].bbox[2] >= STRIP_SHARE * page_width)
            )
            if is_group:
                function = hints[outer].best.get("Function")
                for a in pictures:
                    if function:
                        hints[a].add("Function", *function)
                if outer not in texts:
                    dropped.add(outer)
                continue
            for look in (texts, pictures, icons):
                if look:
                    for a in look:
                        if form := hints[a].best.get("Form"):
                            hints[outer].add("Form", *form)
                    break
            dropped.update(parts)
        for anchor in dropped:
            del boxes[anchor]
        dropped.clear()

        # Not nested in the code, but on top of each other on the page.
        controls = [a for a in boxes if by_index[a].tag in CONTROL_TAGS]
        for anchor in boxes:
            el = by_index[anchor]
            if el.tag in CONTROL_TAGS:
                continue
            if any(_contains(by_index[c].bbox, el.text_bbox or el.bbox) for c in controls):
                dropped.add(anchor)
            elif el.href and not el.text_len and not inside[anchor] and el.tag == "a":
                under = [
                    a for a in boxes
                    if a != anchor and _contains(el.bbox, by_index[a].text_bbox or by_index[a].bbox)
                ]  # fmt: skip
                for a in under:
                    if "Function" not in hints[a].best and "Function" in hints[anchor].best:
                        hints[a].add("Function", *hints[anchor].best["Function"])
                if under:
                    dropped.add(anchor)
        for anchor in dropped:
            del boxes[anchor]

    def _own_hints(self, el: DomElement, by_index: dict[int, DomElement]) -> _Hints:
        found = _Hints()
        for attr, rules in self.own.items():
            for rule in rules:
                if rule.matches(el, by_index):
                    found.add(attr, rule.value, rule.confidence)
                    break  # the first matching rule, in YAML order
        return found

    def _nearest(
        self, el: DomElement, rules: list[_Rule], by_index: dict[int, DomElement]
    ) -> tuple[str, float] | None:
        node = by_index.get(el.parent) if el.parent is not None else None
        while node is not None:
            for rule in rules:
                if rule.matches(node, by_index):
                    return rule.value, rule.confidence
            node = by_index.get(node.parent) if node.parent is not None else None
        return None

    @staticmethod
    def _box(
        el: DomElement, members: list[DomElement], width: float, height: float
    ) -> tuple[float, float, float, float] | None:
        interactive = any(
            m.tag in INTERACTIVE_TAGS or m.href or m.role in INTERACTIVE_ROLES for m in members
        )
        media = el.tag in MEDIA_TAGS or el.tag in CONTROL_TAGS
        # Plain text gets the tight box around its text, not the (often full-width) block.
        x, y, w, h = el.bbox if interactive or media or el.text_bbox is None else el.text_bbox
        left, top = max(0.0, x), max(0.0, y)
        right, bottom = min(float(width), x + w), min(float(height), y + h)
        if right - left < MIN_SIZE or bottom - top < MIN_SIZE:
            return None
        r = lambda v: round(v, 1)  # noqa: E731
        return (r(left), r(top), r(right - left), r(bottom - top))

    @staticmethod
    def _overlays(snapshot: DomSnapshot, els: list[DomElement]) -> list[DomElement]:
        limit = OVERLAY_MAX_VIEWPORT_SHARE * snapshot.viewport.width * snapshot.viewport.height
        return [
            e for e in els if e.position in ("fixed", "sticky") and e.bbox[2] * e.bbox[3] <= limit
        ]

    @staticmethod
    def _covered(
        el: DomElement,
        bbox: tuple[float, float, float, float],
        overlays: list[DomElement],
        by_index: dict[int, DomElement],
    ) -> bool:
        if not overlays:
            return False
        ancestors = set()
        node: DomElement | None = el
        while node is not None:
            ancestors.add(node.i)
            node = by_index.get(node.parent) if node.parent is not None else None
        x, y, w, h = bbox
        for o in overlays:
            if o.i in ancestors:
                continue  # the overlay's own content
            ox, oy, ow, oh = o.bbox
            if x >= ox and y >= oy and x + w <= ox + ow and y + h <= oy + oh:
                return True
        return False
