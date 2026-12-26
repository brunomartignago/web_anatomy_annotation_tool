# How good are the suggestions?

**Status: 26 December 2026, before Bruno's review.** Until that's done, the first two tables show how much two labelers *agree*, not how often they're *right*.

## The test (roadmap 4.2b)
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

## Proposed changes (not applied)
1. **Drop boxes inside a link, button or input that already has one.** Up to 127 fewer extra boxes. This is a change in `dom.py`, not in `dom_hints`.
2. **Links inside a `<header>` or `<footer>` are Menu.** Fixes 33 of the 124 Menu/Blank disputes and breaks 1. Also matching class names fixes 112 but breaks 23, so that needs geometry (4.3) first.
3. **Elements with a "button" or "btn" class are Button.** Fixes 14 of 18 and breaks 11, so it needs a visual check (does it have a fill or border?), which `dom.json` doesn't record yet.

Card and Banner can't be fixed from class names: they matched 0 of 43 and 10 of 40. The agent is the better source for Component until 4.3.

*Fixes* and *breaks* assume the agent's label is right where the two differ, so recheck them after the review.

## Limits
- Five pages, and both labelers were built by the same AI, so they can share mistakes. The review includes 30 random boxes they agree on to measure that.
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
