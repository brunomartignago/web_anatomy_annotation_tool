# Roadmap

Each `- [ ]` item is sized for **one Claude Code session and one PR**. Do them in order inside a phase. Phases 4 and 5 can run in parallel once Phase 2 is done. Tick the box in the same PR that completes the item.

Decisions only Bruno can make are marked **🟡 DECIDE**. Claude Code should stop and ask when it reaches one.

---

## Phase 0: Repo foundation (no behavior change)

- [x] **0.1 Initialize the repo**
  - Run `git init`, move the legacy `*.py` files to `legacy/`, and add the root `.gitignore` (already provided). Delete `claude_code/`, `labels/` and `csv/`. Move `websites/public_websites_for_dataset.csv` to `examples/urls.csv`.
  - Move `images/`, `json/` and the autosaves to `data/legacy/`, which is git-ignored.
  - ✅ `git status` shows no PNGs and nothing under `data/`. `python legacy/annotation_tool_v2.py` still launches.
- [x] **0.2 Write the README, LICENSE and CONTRIBUTING files**
  - The README covers what it is, a link to the research page, a GIF placeholder, quick start, and the roadmap link. CONTRIBUTING explains how to propose a taxonomy class (edit the YAML and open a "taxonomy-proposal" issue).
  - 🟡 DECIDE: license. MIT is simplest. Apache-2.0 adds a patent grant. Also pick a project name (working name: `annotool`).
  - 🟡 DECIDE: dataset policy. Recommendation: publish annotations, URLs and the capture script, but **not** screenshots of third-party sites.
- [x] **0.3 Set up the backend skeleton**
  - `backend/pyproject.toml` (uv, Python ≥3.11, ruff, pytest, pydantic v2, typer, pyyaml). Provide an empty `annotool` CLI with `--version`.
  - ✅ `uv run annotool --version` and `uv run pytest` pass on Windows PowerShell.
- [x] **0.4 Add the taxonomy loader**
  - `taxonomy.py` loads `taxonomies/web-ui.yaml` and validates unique values, unique keys per attribute, and that presets reference existing values. It also returns active vs proposed options.
  - ✅ Tests cover the duplicate-key and unknown-preset-value error cases.
- [x] **0.5 Add the schema and models**
  - `models.py` mirrors `schema/annotation.v1.schema.json`. Add a test that validates model output against the JSON Schema.
- [x] **0.6 Add the legacy migration**
  - `annotool migrate <legacy.json> --image <png> --out <page folder>` converts v1 and v2 files to schema v1. It normalizes inverted coords (30 boxes in the CNN file), converts `[x0,y0,x1,y1]` to `[x,y,w,h]`, drops `expanded` and `Area`, sets `source: legacy` and `status: accepted` (or `suggested` if incomplete), assigns ULIDs, and reads image size from the PNG.
  - ✅ All 6 legacy files in `data/legacy/` migrate and validate. Box counts are unchanged (224). Committed fixtures are copies of the migrated JSON only.
- [x] **0.7 Add CI**
  - `.github/workflows/ci.yml` runs ruff and pytest on Ubuntu and Windows.

## Phase 1: Capture v2 (Playwright)

- [x] **1.1 Full-page capture**
  - `annotool capture examples/urls.csv --project <name>` uses Playwright Chromium at a 1920×1080 viewport. It scrolls to trigger lazy loading, then takes one screenshot with `full_page=True` (no stitching). It writes `page.png` and `meta.json` into a page folder, with the page id taken from the hostname plus an optional path slug.
  - ✅ The Adobe and CNN captures have no repeated sticky headers. The metadata file name matches the PNG.
- [x] **1.2 Detect blocked and consent pages**
  - Flag pages with a tiny file size, near-uniform color, height equal to one viewport, or known consent/captcha selectors as `meta.blocked = true` with a reason. Add `--retry-blocked`, and accept an optional cookie-banner click list in `project.yaml`.
  - ✅ Running against the old list flags most of: bestbuy, homedepot, tesla, crunchyroll, hotels, amazon, loc.gov.
- [x] **1.2b Assisted capture** (added after 1.2 found that about half of the URL list blocks headless browsers)
  - `annotool capture … --assist` (usually with `--retry-blocked`) opens a visible browser for each page. Bruno handles whatever the page asks for (country choice, "I'm not a robot", banners), then presses Enter in the terminal and the tool runs the normal capture on that same page. `s` skips a page, `q` stops. `meta.json` records `assisted: true`. The tool never solves or evades checks itself.
  - ✅ A test shows a page that starts as a 403 wall is captured as not blocked after a (simulated) human step. Manual check by Bruno: `--retry-blocked --assist` on `old-list` recovers most blocked pages.
- [x] **1.3 DOM extraction**
  - `dom_extract.js` produces `dom.json`: visible elements with a document-space bbox, tag, role, aria-label, input type, href presence, text length, font size/weight, background-image flag, position (static/fixed/sticky) and parent index. Use the same Playwright session as the screenshot so the coordinates match.
  - ✅ An overlay debug image (`annotool debug-dom <page>`) shows the DOM boxes aligned with the screenshot within 2 px.
- [x] **1.4 Politeness**
  - Add a per-host delay, a user-agent string that identifies the project, a robots.txt check (warn, don't block), and resume support that skips already-captured pages.

## Phase 2: Web annotator with v2 parity

- [x] **2.1 Server**
  - Build FastAPI with these routes: `GET /api/taxonomy`, `GET /api/projects`, `GET /api/projects/{p}/pages` (with progress counts), `GET /api/pages/{id}`, `PUT /api/pages/{id}/annotations` (atomic write plus ETag to block stale overwrites), and `GET /api/pages/{id}/strips/{n}.webp` (2048-px strips, cached).
  - Add `annotool serve --project <name>` to open the browser.
- [x] **2.2 Frontend scaffold**
  - Set up Vite, React, TS, pnpm, ESLint, Vitest, zustand and immer. Generate types from the JSON Schema with `json-schema-to-typescript` as a `pnpm gen:types` script.
- [x] **2.3 Canvas**
  - Build a stage that lazy-loads strips in view, with zoom (Ctrl+wheel, `+`/`-`, Ctrl+0 to fit width) and pan (middle-drag or Space+drag). Boxes are colored by completeness (empty, partial, complete, selected) with small index tags.
  - ✅ The 91,086-px Unsplash page scrolls smoothly and uses less than 500 MB of browser memory.
- [x] **2.4 Tools**
  - Draw (D), select (S), shift-click multi-select, rubber-band select, Delete/X, and smallest-box-wins hit testing. Undo/redo with Ctrl+Z / Ctrl+Shift+Z uses immer patches. Autosave is debounced at 800 ms, including after undo.
- [x] **2.5 Panels**
  - Build the label panel from the taxonomy (showing mixed values for multi-select), a box list with All/Empty/Partial/Done filters, a progress bar per attribute, and a page queue with `]` / `[`.
- [x] **2.6 Parity check**
  - Walk through every feature in the legacy v2 docstring and confirm it works or is intentionally replaced. Document the result in the PR. → [`docs/PARITY.md`](PARITY.md)

## Phase 3: Fewer clicks

- [x] **3.1 Keymap from YAML**
  - Attribute hotkeys (`f` `n` `c` `t`) open a picker for that attribute, and the option mnemonic sets it. The focused attribute is always visible. A cheat-sheet overlay opens with `?`.
  - ✅ Every option, including Heading and Right Menu, takes at most 2 keystrokes.
- [x] **3.2 Presets**
  - `1`–`9` apply the YAML presets to all selected boxes, and the presets are shown in the panel.
- [x] **3.3 Command palette**
  - `/` opens fuzzy search across all values and presets (for example, "hea" → Heading).
- [x] **3.4a Section boxes and inheritance** (3.4 was split in two)
  - Add a "section" draw mode (Shift+D) and a way to set a box's kind (element / section / component). `kind=section` boxes carry Taxonomy. Elements inside inherit Taxonomy (and Component from `kind=component` boxes) with `label_sources: inherited` and `parent_id`. An explicit label from any other source always wins over inheritance. Inheritance is recomputed inside the edit that changes it (one undo step) and never on load.
  - ✅ Pure tests cover: smallest containing box wins, human labels win, relabeling or deleting a section updates or clears inherited children. Section and component boxes don't count as unfinished elements in progress, filters or Tab navigation (front end and server).
- [x] **3.4b Keep children in sync when a section moves or resizes**
  - Needs move and resize handles for boxes first (2.4 only draws, selects and deletes). Moving or resizing a section re-runs inheritance, so elements that leave it lose its inherited labels and elements that enter it gain them.
  - ✅ In select mode, dragging a box moves it (or the whole selection). The single selected box can be resized from any edge or corner in any tool. Each move or resize is one undo step and stays on the page. Tests cover boxes leaving and entering a section, a section shrinking and undo.
- [x] **3.5 Sticky labels / paint mode**
  - Pick a preset, then each click on a box applies it. Esc exits.
  - ✅ `p` then a digit (or the brush next to a preset) starts painting, with no selection needed. Each click paints the element box under it, as one undo step. A drag paints the element boxes whose centre is inside the band. Section and component boxes are never painted. A digit switches the preset, and Esc, `p`, the toolbar × or picking a tool stops painting. The toolbar, status bar and preset panel show the preset being painted.
- [x] **3.6a Select similar by size and alignment** (3.6 was split in two)
  - Shortcut Shift+A (and a toolbar button) adds boxes of the same kind with the same size within 4 px, in the same row or column as a selected box. It repeats from each box it finds, so one card selects the whole grid.
  - ✅ Pure tests cover: size tolerance, row and column alignment, the repeated search across a grid, other kinds and rejected boxes left out, and nothing found leaves the selection as it was.
- [x] **3.7 Effort metrics**
  - Count actions per page in `history.actions` and show "actions per box" in the progress panel. This is the main KPI.
  - ✅ One action is any command that changes the page (draw, label, preset, paint, delete, move/resize, kind change, undo, redo). Selecting doesn't count. Undo never lowers the count, and the count is saved with the page. Per box divides by the element boxes done in this tool (accepted or edited, not untouched legacy ones). `seconds_active` is still unused.

## Phase 4: Intelligence v1 (DOM + rules + priors)

- [x] **4.1 Suggester framework**
  - Add the `suggest/base.py` protocol, merge policy (never overwrite human labels) and `POST /api/pages/{id}/suggest`. Add a "Suggest" button and `annotool suggest <project>` for batch runs.
  - ✅ Tests with stand-in suggesters cover the merge rules:
    - labels with source human, preset, legacy, inherited or no source are kept;
    - between suggesters, higher confidence wins and ties go to the later one;
    - a matching box (IoU ≥ 0.9, same kind) is labeled instead of duplicated, so a second run adds nothing;
    - rejected boxes are never proposed again;
    - only active values are accepted.

    They also cover run order and crash isolation, the endpoint (If-Match, 412, `only`) and the CLI (`--page`, `--only`, `--dry-run`). The button saves first and applies the result as one undo step. The registry is empty until 4.2.
- [x] **4.2a DOM suggester and `annotool eval`** (4.2 was split in two: no page had both a DOM and hand labels)
  - Turn `dom.json` into boxes and labels using `dom_hints`. Remove noise: drop boxes under 6×6 px or fully covered by others, and collapse wrappers that have one child and the same bbox.
  - `annotool eval <project>` compares DOM suggestions with hand-made boxes: box recall and precision (IoU ≥ 0.5) and per-attribute accuracy, with `--markdown` for EVAL.md.
  - ✅ Tests on synthetic DOMs cover hints, ancestors, collapsing, noise and the selector matcher. The eval math is tested. The suggester is registered, so Suggest works on captured pages.
- [x] **4.2b Evaluate the DOM suggester on 5 pages** (changed: a blind agent labels, Bruno reviews the differences)
  - The `page-labeler` agent labels 5 captured pages from the screenshot alone. `annotool review build` compares it with the suggester, and Bruno answers the grouped differences plus 30 spot checks instead of labeling everything by hand.
  - ✅ Reviewed 2026-12-26. Accuracy and 3 proposed changes are in [`docs/EVAL.md`](EVAL.md), and the settled labels are in the `reviewed` project.
  - Decided 2026-12-26: a picture and its caption are **two boxes** (the CNN rule), because their Form and Function differ.
- [x] **4.2c One box per element** (added after the 4.2b review: 214 of the tool's 772 boxes were unwanted)
  - Simple elements keep the outer box, groups keep their parts, and words inside a sentence have no box of their own.
  - ✅ Tests cover each case. Boxes worth keeping went from 72% to 92% on the reviewed pages and from 82% to 90% on an unseen page (Microsoft). Numbers are in [`docs/EVAL.md`](EVAL.md).
- [ ] **3.6b Select similar by DOM signature** (moved here from Phase 3: it needs boxes linked to DOM nodes, which 4.2 creates)
  - Shift+A first matches boxes with the same DOM signature (tag + role + class stem), then falls back to 3.6a. A box's `dom` link has `index`, `tag`, `role` and `selector` but no classes, so the class stem comes from `dom.json` by `index` (a small endpoint, or the signature stored when 4.2 builds the box).
- [x] **4.3 Rule suggester**
  - Implement the section, column, panel and menu rules from `web-ui.yaml › rules.sections` in `geometry.py` and `suggest/rules.py`, with unit tests on synthetic layouts (1-col, 2-col + left panel, 3-col + right menu, header/sub-header/footer).
  - Decided 2026-12-26: widths are measured against the **content area**, not the page.
  - ✅ Done in `suggest/rules.py`, except sub-headers. It agrees with a blind agent on 83% of elements on six unseen pages. See [`docs/EVAL.md`](EVAL.md).
  - Decided 2026-12-26: when a column has columns inside it, only the **outer** ones are numbered.
- [x] **4.3b Header and footer links are Menu** (proposed in the 4.2b review, needed 4.3's sections)
  - ✅ Component right went from 52% to 71% on the reviewed pages and from 49% to 60% on three unseen pages. See [`docs/EVAL.md`](EVAL.md).
- [ ] **4.4 Prior suggester**
  - Build co-occurrence tables from accepted boxes in the project. Fill in missing attributes and re-rank the presets per project.
- [x] **4.5 Review mode**
  - Suggested boxes are drawn dashed. Enter accepts the box and moves to the next one. Tab moves to the next lowest-confidence box. Backspace rejects. A filter shows only suggestions.

## Phase 5: Research outputs (automates steps 4–7 of the method)

- [ ] **5.1 Research CSV exporter**
  - All exporters skip `suggested` and `rejected` boxes by default (moved here from 4.5).
  - Columns: page, page_type, section, form, function, component, width, height, x, y (bottom-left origin, as in Test 2), plus normalized versions (÷ page width/height).
- [ ] **5.2 YOLO and COCO exporters**
  - Classes come from the taxonomy (choose which attribute, or the combined label). Include a train/val split by page.
- [ ] **5.3 Summarized templates**
  - Render each page's sections, collapsing blank space, into the 24:25 rectangle described in the research, as SVG and PNG.
- [ ] **5.4 Archetype stacking**
  - Overlay the summarized templates of N pages at 100/N % opacity, with an option to drop outliers, grouped by page type. This replaces the manual Figma/XD stacking.
- [ ] **5.5 Stats**
  - `annotool stats` and an in-app page show label distributions, information share per page type and actions-per-box trends.

## Phase 6: Learning (later, once there are more than about 50 fully labeled pages)

- [ ] 6.1 Train a YOLO detector for "element" boxes on pages where the DOM fails (canvas/image-heavy sites).
- [ ] 6.2 Train a crop classifier per attribute that uses DOM features plus pixels.
- [ ] 6.3 Active learning: prioritize pages where the model is least confident.
- [ ] 6.4 Optional vision-LLM suggester plug-in, off by default and bring-your-own-key. 🟡 DECIDE: which provider or providers.

## Phase 7: Community

- [ ] 7.1 Add issue templates and 5–10 `good first issue` items (for example, a new `dom_hint`, a new exporter, or keyboard cheat-sheet polish).
- [ ] 7.2 Document custom taxonomies: write a second example YAML (for example, a mobile-app taxonomy) to prove the system is taxonomy-agnostic.
- [ ] 7.3 Build a GitHub Pages demo: the frontend with a read-only demo project loaded from static JSON.
- [ ] 7.4 Add a short demo GIF to the README and link the repo from the research page.

---

### Open decisions (🟡) collected
1. ~~License (MIT or Apache-2.0) and project name.~~ Decided in 0.2: **MIT**, name **annotool**.
2. ~~Dataset publishing policy: annotations + URLs only (recommended) or screenshots too.~~ Decided in 0.2: **annotations, URLs and the capture script only, no screenshots**.
3. Add `Column 5` and `Overlay` to the active taxonomy? Both are in the theory but weren't in the v2 tool.
4. Keep Left/Right Panel vs Menu as separate labels, or compute Menu from the link ratio and show it read-only?
5. Vision-LLM provider for Phase 6.4, if any.
