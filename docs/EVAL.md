# How good are the suggestions?

**Status: 26 December 2026, reviewed by Bruno.** He answered all 64 questions and 30 spot checks. The settled labels are in the `reviewed` project.

## Result

| Measure | Tool | Agent |
|---|---|---|
| Elements found | 558/567 (98%) | 536/567 (95%) |
| Boxes worth keeping | 558/772 (72%) | 536/536 (100%) |
| Form right | 477/487 (98%), 71 not labeled | 534/536 (100%) |
| Function right | 383/470 (81%), 88 not labeled | 535/536 (100%) |
| Component right | 296/558 (53%) | 532/536 (99%) |
| Template section right | 112/113 (99%), 414 not labeled | 532/536 (99%) |

Spot check: 30 of 30 boxes both labelers agreed on were right.

**Read the agent's column with care.** It's an upper bound:
- Bruno saw a recommended answer for most questions, and nearly all label recommendations sided with the agent. He overruled the recommendation for 39 of 612 answers.
- Labels nobody disputed count as right. The spot check supports that, but with 30 boxes the real error rate could still be up to about 10%.
- "Elements found" can only count elements that at least one labeler boxed.

The tool's column is more solid, because its mistakes are what the review looked at.

**Known problem in `reviewed`:** 27 entries in Amazon's footer have a box for the name *and* one around the whole entry. The review asked about names, descriptions and whole entries in separate questions, so the answers didn't add up to one rule.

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

## Proposed changes (not applied)
1. **Drop boxes inside a link, button or input that already has one.** Up to 96 fewer extra boxes (127, minus the 31 Amazon footer names Bruno kept). This is a change in `dom.py`, not in `dom_hints`.
2. **Links inside a `<header>` or `<footer>` are Menu.** Against the reviewed labels it fixes 29 boxes and breaks 3. Also matching class names reaches many more (112 fixed, 23 broken, measured before the review), so that needs geometry (4.3) first.
3. **Elements with a "button" or "btn" class are Button.** Against the reviewed labels it fixes 14 boxes and breaks 7, so it needs a visual check (does it have a fill or border?), which `dom.json` doesn't record yet.

Card and Banner can't be fixed from class names: they matched 0 of 43 and 10 of 40. The agent is the better source for Component until 4.3.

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
