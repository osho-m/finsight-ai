---
version: 1
slug: "app-py"
primary_target: "app.py"
related_targets: []
---

## Scope

The Streamlit analysis screen (`app.py`). Mode: Operate. Audience: recruiters and interviewers opening the Space from a resume; one-minute read. Task: pick a company, question and as-of date; read the call, its evidence and the honest backtest.

## Direction contract

THESIS: Every analysis is a dated case file: only evidence filed before the as-of stamp is admitted, later evidence is visibly sealed. Refuses the generic KPI-card fintech dashboard.

OWN-WORLD: Manila-tinted side rail (#e2c78d family) holding inputs like a file tab; cool paper-white desk (#f5f6f3) for the work; ink navy (#1d2433) text; carbon blue (#2f4b8f) for data series and links; stamp red (#c2362f) reserved only for the as-of date stamp. Archivo for UI, IBM Plex Mono for figures, dates and file labels. Hairline-ruled tables, no cards, no shadows.

STORY: Visitor sees the company and a red AS OF stamp, reads BUY/HOLD/SELL with calibrated odds and the plain note that the backtest found no edge, scans admitted exhibits (four agents), sees sealed later headlines, then the tabs for reasoning, cited 10-K answer and backtest.

FIRST VIEWPORT: Left manila rail: brand, file tab, company select, question, analysis date, "Open case" button, admission note. Desk: header row with company name and ticker meta left, rotated red AS OF stamp right, 2px ink rule below. Below: left column verdict (signal word in signal colour, odds, note) and exhibits table; right column price chart owning the half.

FORM: Case File, position 6 of 7 on my ordered list; seed:6ba2489270deee94.

Signature move: the red as-of rubber stamp, plus sealed rows for post-date evidence.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance

## Raises from declined challengers

- Ticket Wallet: post-date headlines show struck through and stamped SEALED, never silently dropped.
- Catalog Sleeve: the price chart alone owns the right half of the first viewport.
- Orienteering Map: stamp red is reserved for the as-of date.
- Transit Diagram: agent scores in one strict column grammar, no decorative dividers.

## Constraints

Streamlit widgets and layout primitives stay; styling via `.streamlit/config.toml` theme and injected CSS/HTML. Keep honest backtest framing, numbered 10-K citations, the point-in-time date control, and the not-financial-advice note.
