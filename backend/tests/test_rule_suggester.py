"""Template sections from the layout (roadmap 4.3), on synthetic pages."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from annotool.capture.dom import DomSnapshot
from annotool.models import PageFile, PageInfo, TaxonomyRef
from annotool.suggest import default_suggesters
from annotool.suggest.base import run_suggesters
from annotool.suggest.rules import RuleSuggester, section_of
from annotool.taxonomy import load_taxonomy

REPO = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
W, H = 1920, 3000


@pytest.fixture(scope="module")
def taxonomy():
    return load_taxonomy(REPO / "taxonomies" / "web-ui.yaml")


class Page:
    """Builds a dom.json: `box` adds a container, `text` and `img` add content."""

    def __init__(self):
        self.els = []
        self.body = self.box(None, 0, 0, W, H, tag="body")

    def box(self, parent, x, y, w, h, tag="div", **extra):
        i = len(self.els)
        el = {"i": i, "parent": parent, "tag": tag, "bbox": [x, y, w, h], "position": "static"}
        self.els.append(el | extra)
        return i

    def text(self, parent, x, y, w, h=20, tag="p", **extra):
        return self.box(parent, x, y, w, h, tag, text_len=20, text_bbox=[x, y, w, h], **extra)

    def img(self, parent, x, y, w, h):
        return self.box(parent, x, y, w, h, "img")

    def row(self, parent, y, h, xs, tag="p", **extra):
        """A row of side-by-side blocks, each [x, width], with two texts in each."""
        row = self.box(parent, xs[0][0], y, xs[-1][0] + xs[-1][1] - xs[0][0], h)
        for x, w in xs:
            cell = self.box(row, x, y, w, h)
            self.text(cell, x, y, w * 0.8, 20, tag, **extra)
            self.text(cell, x, y + h - 20, w * 0.8, 20, tag, **extra)
        return row

    def snapshot(self):
        size = {"width": W, "height": H}
        return {
            "version": 1,
            "page": size,
            "viewport": {"width": W, "height": 1080},
            "scroll": {"x": 0, "y": 0},
            "elements": self.els,
        }


def sections(taxonomy, page):
    snapshot = DomSnapshot.model_validate(page.snapshot())
    return RuleSuggester.from_taxonomy(taxonomy).sections(snapshot)


def labels(taxonomy, page):
    return [s.label for s in sections(taxonomy, page)]


def centered(page, y=400, h=600):
    """A centered body container, 1000 px wide, that sets the content area."""
    main = page.box(page.body, 460, y, 1000, h, "main")
    page.text(main, 460, y, 1000, 40)
    return main


def test_header_body_footer(taxonomy):
    page = Page()
    header = page.box(page.body, 0, 0, W, 100, "header")
    page.text(header, 20, 30, 100)
    centered(page)
    footer = page.box(page.body, 0, 2800, W, 200, "footer")
    page.text(footer, 20, 2850, 100)
    assert labels(taxonomy, page) == ["Header", "Column 0", "Footer"]


def test_header_and_footer_named_only_by_class(taxonomy):
    page = Page()
    header = page.box(page.body, 0, 0, W, 60, classes=["GlobalHeader"])
    page.text(header, 20, 30, 100)
    main = centered(page)
    card = page.box(main, 460, 500, 1000, 60, classes=["card__header"])  # not at the top
    page.text(card, 460, 500, 300)
    footer = page.box(page.body, 0, 2800, W, 200, id="navFooter")
    page.text(footer, 20, 2850, 100)
    assert labels(taxonomy, page) == ["Header", "Column 0", "Footer"]


def test_columns_are_measured_against_the_content_area(taxonomy):
    # Four columns of 250 px: 13% of the page, 25% of the 1000 px content area.
    page = Page()
    main = centered(page)
    page.row(main, 500, 300, [(460, 230), (710, 230), (960, 230), (1210, 230)])
    found = sections(taxonomy, page)
    assert [s.label for s in found] == [
        "Column 0", "Column 1", "Column 2", "Column 3", "Column 4",
    ]  # fmt: skip
    assert found[2].bbox[1] == 500


def test_rows_with_the_same_columns_are_one_section_each(taxonomy):
    page = Page()
    main = centered(page)
    page.row(main, 500, 100, [(460, 490), (970, 490)])
    page.row(main, 620, 100, [(460, 490), (970, 490)])
    page.text(main, 460, 750, 900, 30, "h2")  # a title starts new sections
    page.row(main, 800, 100, [(460, 490), (970, 490)])
    found = sections(taxonomy, page)
    assert [s.label for s in found] == [
        "Column 0", "Column 1", "Column 2", "Column 0", "Column 1", "Column 2",
    ]  # fmt: skip
    assert found[1].bbox[1] == 500 and found[1].bbox[3] == 220


def test_five_blocks_or_narrow_ones_are_a_grid(taxonomy):
    page = Page()
    main = centered(page)
    page.row(main, 500, 100, [(460 + 200 * i, 190) for i in range(5)])
    assert labels(taxonomy, page) == ["Column 0"]


def test_left_panel_and_right_menu(taxonomy):
    page = Page()
    main = centered(page)
    page.row(main, 500, 300, [(460, 150), (630, 830)])
    assert labels(taxonomy, page) == ["Column 0", "Left Panel", "Column 0"]

    page = Page()
    main = centered(page)
    row = page.row(main, 500, 300, [(460, 260), (740, 260), (1020, 260)])
    page.els[row]["bbox"][2] = 1000
    side = page.box(row, 1300, 500, 160, 300)
    for i in range(5):
        page.text(side, 1300, 500 + 60 * i, 100, 20, "a", href=True)
    assert labels(taxonomy, page) == [
        "Column 0", "Column 1", "Column 2", "Column 3", "Right Menu",
    ]  # fmt: skip


def test_text_on_an_image_is_one_block_beside_it_is_two(taxonomy):
    page = Page()
    main = centered(page)
    hero = page.box(main, 460, 500, 1000, 400)
    page.img(hero, 460, 500, 1000, 400)
    page.text(hero, 500, 600, 300)
    assert labels(taxonomy, page) == ["Column 0"]

    page = Page()
    main = centered(page)
    hero = page.box(main, 460, 500, 1000, 400)
    page.img(hero, 460, 500, 480, 400)
    page.text(page.box(hero, 980, 500, 480, 400), 980, 600, 400)
    assert labels(taxonomy, page) == ["Column 0", "Column 1", "Column 2"]


def test_a_page_wide_image_running_behind_the_next_row_does_not_join_them(taxonomy):
    page = Page()
    page.img(page.box(page.body, 0, 100, W, 600), 0, 100, W, 600)
    page.text(page.body, 500, 300, 400)
    main = page.box(page.body, 460, 600, 1000, 800, "main")
    page.row(main, 600, 300, [(460, 490), (970, 490)])
    assert labels(taxonomy, page) == ["Column 0", "Column 1", "Column 2"]


def test_a_slight_vertical_overlap_does_not_join_rows(taxonomy):
    page = Page()
    main = centered(page)
    page.img(main, 460, 500, 1000, 340)
    page.row(main, 800, 300, [(460, 490), (970, 490)])
    assert labels(taxonomy, page) == ["Column 0", "Column 1", "Column 2"]


def test_the_last_column_counts_a_gap_too(taxonomy):
    page = Page()
    main = centered(page)  # 190 px is under 20% of 1000 px, but 190 + a 40 px gap isn't
    page.row(main, 500, 300, [(460 + 230 * i, 190) for i in range(4)])
    assert labels(taxonomy, page)[1:] == ["Column 1", "Column 2", "Column 3", "Column 4"]


def test_column_width_is_the_columns_box_not_its_text(taxonomy):
    page = Page()
    main = centered(page)
    row = page.box(main, 460, 500, 1000, 300)
    for i in range(4):  # short texts, 20 px in from the edge of 250 px tiles
        tile = page.box(row, 460 + 250 * i, 500, 250, 300)
        page.text(tile, 480 + 250 * i, 700, 100)
    assert labels(taxonomy, page)[1:] == ["Column 1", "Column 2", "Column 3", "Column 4"]


def test_a_carousel_is_one_block(taxonomy):
    page = Page()
    main = centered(page)
    slider = page.box(main, 460, 500, 1000, 300, classes=["product-carousel"])
    page.row(slider, 500, 300, [(460, 320), (800, 320), (1140, 320)])
    # All of it is visible and nothing moves it: just three columns.
    assert labels(taxonomy, page) == ["Column 0", "Column 1", "Column 2", "Column 3"]
    last = page.els[-3]
    last["clipped"] = True  # by less than a pixel
    assert "Column 3" in labels(taxonomy, page)
    last["bbox"][2] = 200  # really cut off
    assert labels(taxonomy, page) == ["Column 0"]

    page = Page()  # not called a carousel, but it has an arrow on it
    main = centered(page)
    slider = page.box(main, 460, 500, 1000, 300)
    page.row(slider, 500, 300, [(460, 320), (800, 320), (1140, 320)])
    arrow = page.box(slider, 1430, 600, 30, 100, position="absolute")
    page.box(arrow, 1430, 600, 30, 100, "button")
    assert labels(taxonomy, page) == ["Column 0"]


def test_a_text_and_its_button_are_one_banner(taxonomy):
    page = Page()
    main = centered(page)
    strip = page.box(main, 460, 500, 1000, 60)
    page.text(page.box(strip, 460, 500, 600, 60), 460, 520, 500)
    page.text(page.box(strip, 1100, 500, 360, 60), 1200, 510, 200, 40, "button")
    assert labels(taxonomy, page) == ["Column 0"]


def test_text_for_screen_readers_is_not_layout(taxonomy):
    page = two_columns()
    page.box(1, 460, 500, 1, 1, "h2", text_len=20, text_bbox=[460, 500, 900, 300])
    assert labels(taxonomy, page) == ["Column 0", "Column 1", "Column 2"]


def test_a_grid_called_carousel_is_still_a_grid(taxonomy):
    page = Page()
    main = centered(page)
    grid = page.box(main, 460, 500, 1000, 620, classes=["carousel-grid"])
    for y in (500, 820):
        for x in (460, 970):
            page.text(page.box(grid, x, y, 490, 300), x, y, 400, 280)
    assert labels(taxonomy, page) == ["Column 0", "Column 1", "Column 2"]


def test_a_layer_over_the_whole_screen_is_not_layout(taxonomy):
    page = two_columns()
    page.box(page.body, 0, 0, W, 1080, "iframe", position="fixed")
    assert labels(taxonomy, page) == ["Column 0", "Column 1", "Column 2"]


def test_a_bar_fixed_or_sticky_at_the_top_is_the_header(taxonomy):
    page = two_columns()
    bar = page.box(page.body, 0, 0, W, 50, position="fixed")
    page.text(bar, 20, 15, 100)
    assert labels(taxonomy, page) == ["Header", "Column 0", "Column 1", "Column 2"]

    page = two_columns()
    top = page.box(page.body, 0, 0, W, 50, "header")
    page.text(top, 20, 15, 100)
    bar = page.box(page.body, 0, 50, W, 80, position="sticky", classes=["main-header"])
    page.text(bar, 20, 80, 100)
    found = sections(taxonomy, page)
    assert [s.label for s in found] == ["Header", "Column 0", "Column 1", "Column 2"]
    assert found[0].bbox[1] + found[0].bbox[3] == 100


def test_content_spilling_out_of_its_box_does_not_join_rows(taxonomy):
    page = Page()  # a closed menu whose hidden items hang over the body
    header = page.box(page.body, 0, 0, W, 60, "header")
    page.text(header, 20, 20, 100)
    page.text(header, 460, 300, 300, 500)
    bar = page.box(page.body, 0, 60, W, 60)
    page.text(bar, 460, 80, 1000, 600)
    main = page.box(page.body, 460, 400, 1000, 1500, "main")
    page.row(main, 400, 1500, [(460, 490), (970, 490)])
    assert labels(taxonomy, page)[-2:] == ["Column 1", "Column 2"]


def test_an_absolute_piece_does_not_join_rows(taxonomy):
    page = Page()
    main = centered(page, h=900)
    page.row(main, 500, 300, [(460, 490), (970, 490)])
    page.text(main, 460, 810, 1000, 40, "h2")
    page.row(main, 860, 300, [(460, 490), (970, 490)])
    page.box(main, 1400, 480, 50, 700, "svg", position="absolute")
    assert labels(taxonomy, page) == [
        "Column 0", "Column 1", "Column 2", "Column 0", "Column 1", "Column 2",
    ]  # fmt: skip


def test_a_tall_overlap_is_looked_into(taxonomy):
    page = Page()
    a = page.box(page.body, 460, 100, 1000, 2000)
    page.row(a, 100, 2000, [(460, 490), (970, 490)])
    b = page.box(page.body, 460, 150, 1000, 1900)
    page.text(b, 460, 150, 1000, 1900)
    assert {"Column 1", "Column 2"} <= set(labels(taxonomy, page))


def test_which_boxes_are_headers(taxonomy):
    page = two_columns()  # below an ad
    ad = page.box(page.body, 460, 0, 1000, 290)
    page.text(ad, 460, 20, 900, 250)
    header = page.box(page.body, 360, 290, 1200, 60, "header")
    page.text(header, 460, 300, 100)
    assert labels(taxonomy, page)[:2] == ["Header", "Column 0"]

    page = two_columns()  # a navigation bar; and a hero that is only called "header"
    nav = page.box(page.body, 0, 0, W, 100, "nav")
    page.text(nav, 460, 30, 100)
    hero = page.box(page.body, 0, 100, W, 280, classes=["hero__header"])
    page.text(hero, 460, 200, 300)
    found = sections(taxonomy, page)
    assert [s.label for s in found][:2] == ["Header", "Column 0"]
    assert found[0].bbox[3] < 100


def test_floating_boxes_are_not_layout(taxonomy):
    page = Page()
    main = centered(page)
    page.row(main, 500, 300, [(460, 490), (970, 490)])
    chat = page.box(page.body, 1700, 600, 200, 80, position="fixed")
    page.text(chat, 1710, 610, 100)
    assert labels(taxonomy, page) == ["Column 0", "Column 1", "Column 2"]


def test_an_element_belongs_to_the_section_around_it_or_the_nearest():
    big, small = ((0, 0, 1000, 1000), "big"), ((100, 100, 200, 200), "small")
    assert section_of((150, 150, 20, 20), [big, small]) == small
    assert section_of((1040, 500, 20, 20), [big, small]) == big  # 50 px outside
    assert section_of((1500, 500, 20, 20), [big, small]) is None


# ── As a suggester ──


def run(taxonomy, folder, page_file, page):
    folder.mkdir(exist_ok=True)
    (folder / "dom.json").write_text(json.dumps(page.snapshot()), encoding="utf-8")
    return run_suggesters(
        page_file, default_suggesters(taxonomy), taxonomy=taxonomy, folder=folder, now=NOW
    )


def blank():
    return PageFile(
        taxonomy=TaxonomyRef(id="web-ui", version="1.0"),
        page=PageInfo(id="p", image="page.png", width=W, height=H),
        annotations=[],
    )


def two_columns():
    page = Page()
    main = centered(page)
    page.row(main, 500, 300, [(460, 490), (970, 490)])
    return page


def test_elements_get_the_section_they_are_in_and_reruns_add_nothing(taxonomy, tmp_path):
    once, reports = run(taxonomy, tmp_path / "p", blank(), two_columns())
    assert [r.suggester for r in reports] == ["dom", "rule"]
    assert all(r.error is None and not r.dropped for r in reports), reports
    elements = [b for b in once.annotations if b.kind == "element"]
    assert [b.labels["Taxonomy"] for b in elements] == [
        "Column 0", "Column 1", "Column 1", "Column 2", "Column 2",
    ]  # fmt: skip
    assert {b.label_sources["Taxonomy"] for b in elements} == {"rule"}
    twice, _ = run(taxonomy, tmp_path / "p", once, two_columns())
    assert twice == once


def test_links_in_the_header_and_footer_are_menu(taxonomy, tmp_path):
    page = Page()  # no nav, header or footer tags: only the sections say what they are
    bar = page.box(page.body, 0, 0, W, 60, classes=["GlobalHeader"])
    page.text(bar, 20, 20, 100, tag="a", href=True)
    page.text(bar, 300, 20, 100)
    search = page.box(bar, 900, 10, 200, 40, "form", role="search")
    page.text(search, 900, 20, 100, tag="a", href=True)
    main = centered(page)
    page.text(main, 460, 600, 100, tag="a", href=True)
    foot = page.box(page.body, 0, 2800, W, 200, id="navFooter")
    page.text(foot, 20, 2850, 100, tag="a", href=True)
    done, reports = run(taxonomy, tmp_path / "p", blank(), page)
    assert all(r.error is None and not r.dropped for r in reports), reports
    found = {b.bbox[:2]: b for b in done.annotations if b.kind == "element"}
    component = {at: b.labels["Component"] for at, b in found.items()}
    assert component[(20, 20)] == component[(20, 2850)] == "Menu"
    assert found[(20, 20)].label_sources["Component"] == "rule"
    assert component[(300, 20)] == "Blank"  # a text, not a link
    assert component[(900, 20)] == "Search bar"  # the closer group is surer
    assert component[(460, 600)] == "Blank"  # a link in the body
    again, _ = run(taxonomy, tmp_path / "p", done, page)
    assert again == done


def test_a_persons_section_wins(taxonomy, tmp_path):
    once, _ = run(taxonomy, tmp_path / "p", blank(), two_columns())
    page_file = once.model_copy(deep=True)
    in_sections = [b for b in page_file.annotations if b.kind == "section"]
    left = next(b for b in in_sections if b.labels["Taxonomy"] == "Column 1")
    left.bbox = (460, 480, 600, 400)  # moved and relabeled by hand
    left.labels = {"Taxonomy": "Left Menu"}
    left.label_sources = {"Taxonomy": "human"}
    left.status = "edited"
    again, _ = run(taxonomy, tmp_path / "p", page_file, two_columns())
    found = [b for b in again.annotations if b.kind == "section"]
    assert sorted(b.labels["Taxonomy"] for b in found) == ["Column 0", "Column 2", "Left Menu"]
    inside = [b for b in again.annotations if b.kind == "element" and b.bbox[0] == 460]
    assert [b.labels["Taxonomy"] for b in inside] == ["Column 0", "Left Menu", "Left Menu"]
