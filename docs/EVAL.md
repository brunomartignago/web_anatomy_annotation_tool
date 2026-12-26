# How good are the suggestions?

**Status: 26 December 2026, reviewed by Bruno.** He answered all 64 questions and 30 spot checks. The settled labels are in the `reviewed` project.

## Result

This is the tool as it was during the review. For the current version, see [One box per element](#one-box-per-element-26-december-2026).

| Measure | Tool | Agent |
|---|---|---|
| Elements found | 558/567 (98%) | 509/567 (90%) |
| Boxes worth keeping | 558/772 (72%) | 509/536 (95%) |
| Form right | 504/514 (98%), 44 not labeled | 507/509 (100%) |
| Function right | 387/470 (82%), 88 not labeled | 504/509 (99%) |
| Component right | 296/558 (53%) | 505/509 (99%) |
| Template section right | 112/113 (99%), 445 not labeled | 505/509 (99%) |

Spot check: 30 of 30 boxes both labelers agreed on were right.

**Read the agent's column with care.** It's an upper bound:
- Bruno saw a recommended answer for most questions, and nearly all label recommendations sided with the agent. He overruled the recommendation for 39 of 612 answers.
- Labels nobody disputed count as right. The spot check supports that, but with 30 boxes the real error rate could still be up to about 10%.
- "Elements found" can only count elements that at least one labeler boxed.

The tool's column is more solid, because its mistakes are what the review looked at.

**Corrected after the review:** Amazon's 31 footer entries ("Amazon Music / Stream millions of songs") are now two boxes each, name (Heading) and description (Text), by Bruno's decision. The review had asked about names, descriptions and whole entries separately, which left overlapping boxes. The table includes this fix, so it differs from what `annotool review apply` prints.

## The test (roadmap 4.2b), and how far the two agreed before the review
Five captured pages were labeled twice, independently:
- **Tool**: the DOM suggester (`suggest/dom.py`), which reads the page's code.
- **Agent**: a vision agent ([`page-labeler`](../.claude/agents/page-labeler.md)) that only sees the screenshot. It works in a separate project without `dom.json` or suggestions. Its tool calls were checked afterwards and it opened nothing off-limits.

Amazon also has 145 boxes that Bruno drew by hand earlier (no labels). They're the only human reference here.

| Page | Agent | Tool | Same element (padding differs) | Only agent | Only tool |
|---|---|---|---|---|---|
| www_amazon_com | 186 | 306 | 183 (31) | 3 | 123 |
| www_hp_com | 86 | 110 | 83 (9) | 3 | 27 |
| www_netflix_com | 70 | 100 | 68 (0) | 2 | 32 |
| www_nps_gov | 85 | 111 | 85 (3) | 0 | 26 |
| www_usa_gov | 109 | 145 | 108 (8) | 1 | 37 |
| **All** | 536 | 772 | 527 (51) | 9 | 245 |

| Attribute | Same label | Kappa | Tool gave no label |
|---|---|---|---|
| Form | 444/456 (97%) | 0.93 | 71 |
| Function | 351/439 (80%) | 0.69 | 88 |
| Component | 261/527 (50%) | 0.35 | 0 |
| Taxonomy | 108/113 (96%) | 0.91 | 414 |

| Against boxes drawn by hand | Found | Of its own boxes, matched |
|---|---|---|
| www_amazon_com, agent | 108/145 (74%) | 108/186 (58%) |
| www_amazon_com, tool | 140/145 (97%) | 140/306 (46%) |

*Same element* means the boxes overlap (IoU ≥ 0.5), or one box holds exactly one box of the other labeler (same element, different padding). Boxes are paired by geometry only. Kappa is agreement beyond chance (1 is perfect, 0 is guessing). *Matched* against hand-drawn boxes uses IoU ≥ 0.5 only.

## What it says
- **The tool finds almost everything.** It has 98% of the agent's elements and 97% of Bruno's Amazon boxes.
- **It draws too many boxes.** 245 of its 772 boxes have no match. About half (127) are pieces of an element that already has a box, such as the text inside a button.
- **Form is solved** (97% agreement). **Function is good** (80%).
- **Component is weak** (50%). The tool falls back to Blank when the code has no `<nav>` or "card" class.
- **Template section is mostly missing.** The tool only knows Header and Footer, so it gave no section for 414 of the 527 shared elements. Columns are roadmap 4.3.
- **The agent's 74% on Amazon is mostly a rule difference.** Bruno drew picture and caption as one box there, and whole carousel slides as one box. On CNN he drew image and title separately, and the agent was told the CNN rule. Bruno has since confirmed the CNN rule (two boxes), so his Amazon boxes for product tiles and slides don't follow the current rule.

## Proposed changes (1 and 2 applied, 3 not)
1. **One box per element.** Done, see below.
2. **Links in the header and footer are Menu.** Done, using the detected sections. See [Header and footer links are Menu](#header-and-footer-links-are-menu-26-december-2026).
3. **Elements with a "button" or "btn" class are Button.** Against the reviewed labels it fixes 14 boxes and breaks 7, so it needs a visual check (does it have a fill or border?), which `dom.json` doesn't record yet.

Card and Banner can't be fixed from class names: they matched 0 of 43 and 10 of 40. The agent is the better source for Component in the body.

## One box per element (26 December 2026)
The DOM suggester now leaves one box per element (`dom.py › _untangle`):
- **Simple element** (a button with a text and an icon): keeps the outer box and drops the pieces.
- **Group** (a link around a picture and caption, or a name and description): keeps the parts and drops the outer box.
- Words inside a sentence, empty links stretched over other boxes, and labels lying on a form field are dropped.

| Page set | Measure | Before | After |
|---|---|---|---|
| 5 reviewed pages (used to tune the rules) | Boxes worth keeping | 558/772 (72%) | 546/592 (92%) |
| | Elements found | 558/567 (98%) | 546/567 (96%) |
| | Function right | 387/470 (82%) | 407/477 (85%) |
| Microsoft (never used for tuning) | Boxes worth keeping | 124/151 (82%) | 124/138 (90%) |
| | Elements found | 124/139 (89%) | 124/139 (89%) |
| | Function right | 86/103 (83%) | 92/108 (85%) |

- **Microsoft is the number to trust**, with one caveat: its labels come from the blind agent and Bruno hasn't reviewed them. The page was chosen and the rules were committed before anyone saw its result. Now that it has been looked at, use another page for the next test.
- **What it costs:** 12 more missed elements on the reviewed pages. Ten are Amazon's "33% off / Limited time deal" pairs, which now get one box instead of two.
- **What it still misses on Microsoft:** ten of the 15 are carousel controls and very padded menu links. The menu links are boxed, but too loosely to count as a match.
- **Not fixed:** Component (52% on the reviewed pages, 59% on Microsoft) and columns.

## Template sections (roadmap 4.3, 26 December 2026)
`suggest/rules.py` finds the header, footer, columns, panels and menus. Widths are measured against the **content area**, which replaces the page-width rule. A blind agent marked the sections on 19 pages from the screenshots alone. The score is the share of the tool's element boxes that get the same section from both.

Each set of new pages was scored once with committed rules, before anyone had looked at its results. After that, it was used to improve the rules.

| Pages | First look | Final rules |
|---|---|---|
| 6 known pages (Amazon, HP, Netflix, NPS, USA.gov, Microsoft), used for tuning | – | 716/728 (98%) |
| New set 1: Census, IBM, Target | 379/523 (72%) | 490/523 (94%) |
| New set 2: Al Jazeera, Intel, Samsung, SSA | 421/784 (54%) | 747/784 (95%) |
| **New set 3: BBC, FEMA, Figma, NASA, Wikipedia, Zappos** | **979/1174 (83%)** | same rules |

- **Expect about 83% on a new page**, from 69% (BBC) to 95% (Zappos). Elements that the agent put in columns or panels are harder: 305/427 (71%).
- **The later fixes helped only some pages.** The first version scores 995/1174 (85%) on set 3, about the same as the final one. The fixes are for pages where one odd element (a dialog, a hidden menu) turned the whole body into a single block: Al Jazeera went from 18% to 97%. On set 3, Figma and Wikipedia got worse.
- **Columns inside columns.** On BBC, a wide area beside a sidebar has columns of its own. The tool numbers the outer split and the agent numbered the inner columns. Bruno chose the outer columns on 2026-12-26, so the tool was right there. The agent's marks and the scores above predate that decision and haven't been redone.
- **Other known errors:** a carousel title with its arrows is read as two columns (BBC), and IBM's column numbers are off by one where the first column holds only a title. Sub-headers aren't detected.
- **The reviewed labels were updated to the new rule.** In the `reviewed` project, 88 elements on USA.gov (64), Netflix (12) and NPS (12) went from Column 0 to Column 1–4 on 2026-12-26. Only the section label changed, its source is now `rule`, and the blind agent gives the same label for all 88. Bruno checked all 88 the same day and found no mistakes. The review results at the top of this page predate this, and re-running `review apply` doesn't include it.
- The agent is the only reference here. Bruno hasn't reviewed these sections.

## Header and footer links are Menu (26 December 2026)
The rule suggester gives links in a detected header or footer the Component Menu (`web-ui.yaml › rules.sections.components`, confidence 0.7). A more specific hint, such as a search form, still wins.

| Pages | Component right, before | After | Fixed / broken |
|---|---|---|---|
| 5 reviewed pages | 284/546 (52%) | 390/546 (71%) | 109 / 3 |
| **3 new pages: White House, Crunchbase, Thumbtack** | **164/335 (49%)** | **201/335 (60%)** | 41 / 4 |

- Both versions were scored on the same new pages, and the rule was committed before their results were seen. The labels on those pages come from the blind agent alone.
- The gain depends on the page. Thumbtack went from 38% to 67%, Crunchbase from 50% to 53%, and White House lost one (45 to 44 of 70), because its links were already Menu.
- **What's left is in the body:** 119 of the 134 remaining mistakes on the new pages. Mostly Card, List item, Banner, Carousel and Tab, which the tool confuses with each other or leaves Blank.

## Limits
- Five pages, and both labelers were built by the same AI, so they can share mistakes. The 30 spot checks are the only test of that.
- The agent's instructions were clarified after its first page (NPS), before anyone looked at the tool's answers. NPS was labeled with the earlier version.
- The agent also loads `CLAUDE.md`, which describes the suggester in general terms.

## Run it again
```powershell
cd backend
uv run annotool agent prepare ua-check www_nps_gov --to agent-blind
# ask Claude Code: "use the page-labeler agent on data/projects/agent-blind/pages/www_nps_gov"
uv run annotool review build ua-check --advice ../data/projects/agent-blind/advice.json
uv run annotool review apply <decisions.json> --to reviewed
```
