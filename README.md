# annotool

An open-source tool for **annotating web page screenshots with a multi-axis UI taxonomy**. Every visible element gets one value on each of three axes, **Form** (what it looks like), **Function** (what it does) and **Component** (what it belongs to), and sits in a **template section** (Header, Columns, Panels, Footer…). Stacking many annotated pages reveals the recurring structures (archetypes) behind web layouts.

It is built for the research described at <https://brunomartignago.github.io/pages/research1.html>. [Part 3](https://brunomartignago.github.io/pages/research3.html) shows how the tool works and how it was built.

<!-- TODO (roadmap 7.4): replace with a short demo GIF -->
> 🎬 *Demo GIF coming soon.*

## Status

**Usable, and still changing.** The tool captures a page, finds its elements, suggests their labels and template sections, and lets you review each suggestion in a local web app. [How good are the suggestions?](docs/EVAL.md) has the numbers. Labels for components (Card, Banner, List item…) are the weakest part, and there are no spreadsheet exports yet: the output is one JSON file per page.

See the [roadmap](docs/ROADMAP.md) for what's done and what's next. The original tkinter tool is kept in [`legacy/`](legacy/) for reference.

## Quick start

You need [Git](https://git-scm.com/downloads), [uv](https://docs.astral.sh/uv/getting-started/installation/) (it takes care of Python) and [Node.js](https://nodejs.org/) 20.19 or newer. Set it up once:

```bash
git clone https://github.com/brunomartignago/web_anatomy_annotation_tool.git
cd web_anatomy_annotation_tool

cd frontend
npx pnpm install
npx pnpm build

cd ../backend
uv sync
uv run playwright install chromium
```

Then, from the `backend` folder, capture some pages and open them:

```bash
uv run annotool capture https://www.usa.gov https://www.nps.gov --project demo
uv run annotool serve --project demo
```

In the app:

1. Press **Suggest**. Suggestions have dashed outlines.
2. `Tab` goes to the suggestion the tool is least sure about. `Enter` accepts it, `Backspace` rejects it.
3. To fix a label, press the key for the question, then the key for the answer: `n` `u` is Function, Button. `1` to `9` apply common combinations.
4. `D` draws a missing box, and `]` opens the next page. Everything saves by itself. `?` lists all the shortcuts.

### A second opinion from an AI agent

The repository includes [`page-labeler`](.claude/agents/page-labeler.md), a [Claude Code](https://claude.com/claude-code) agent that labels a page from its screenshot alone, without seeing the tool's suggestions. It sends the screenshot to Claude, so don't use it on confidential pages.

```bash
uv run annotool agent prepare demo www_usa_gov --to agent-blind
# in Claude Code: Use the page-labeler agent on data/projects/agent-blind/pages/www_usa_gov
uv run annotool review build demo
```

The last command compares both and writes a page of questions to `data/projects/agent-blind/review/index.html`.

## Capturing pages

`capture` takes addresses or a CSV file such as `../examples/urls.csv`. Each page lands in `data/projects/demo/pages/<page id>/` as `page.png`, `meta.json` and `dom.json` (every visible element's box). Running the command again resumes: pages that already have a capture are skipped (use `--recapture` to redo them).

Capture tries to be a polite visitor. Its user agent names the project and links to this repository. Pages on the same site are at least 5 seconds apart (`--delay`). It checks each site's robots.txt: by default it captures anyway and records a warning, and with `--obey-robots` it skips disallowed pages. Pages that show a bot check, region block or error page instead of the real site get `"blocked": true` with the reasons. Recapture them later with `--retry-blocked`.

Many sites block automated browsers. For those, use **assisted capture**: a visible browser opens each blocked page, you handle whatever it asks for (choose a country, tick "I'm not a robot"), then press Enter in the terminal and the tool captures that page. `s` skips a page, `q` stops. The tool never solves these checks itself.

```bash
uv run annotool capture ../examples/urls.csv --project demo --retry-blocked --assist --browser msedge
```

`--browser chrome` or `--browser msedge` uses the browser installed on your computer instead of Playwright's bundled Chromium. To dismiss cookie banners before the screenshot, list the button selectors in `data/projects/demo/project.yaml`, preferably the "Reject all" ones:

```yaml
consent_clicks:
  - "#onetrust-reject-all-handler"
```

## How it's organized

| Path | What it is |
|---|---|
| [`taxonomies/web-ui.yaml`](taxonomies/web-ui.yaml) | **Source of truth** for labels, keyboard mnemonics, presets and suggestion rules |
| [`schema/annotation.v1.schema.json`](schema/annotation.v1.schema.json) | The annotation file format, shared by backend and frontend |
| [`docs/`](docs/) | [Architecture](docs/ARCHITECTURE.md), [taxonomy](docs/TAXONOMY.md), [audit of the legacy code](docs/AUDIT.md), [roadmap](docs/ROADMAP.md) |
| [`examples/urls.csv`](examples/urls.csv) | Seed list of 90 public websites by category |
| [`legacy/`](legacy/) | The original tkinter tool, kept for reference |

## Data policy

This repository publishes **annotations, URL lists and the capture script**, but **not screenshots** of third-party websites. Those pages belong to their owners. To reproduce a dataset, capture the pages yourself from the URL list. Captured data lives in `data/`, which is git-ignored.

## Contributing

Contributions are welcome, especially new taxonomy classes, exporters and suggesters. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE) © 2026 Bruno Martignago
