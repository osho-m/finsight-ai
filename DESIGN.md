# Design

The Markets Page: each analysis reads like a markets-page story. The call is the headline, the standfirst states the honest backtest result, the chart leads the main column, and a narrow side column carries the committee scores, the filing citations and the headlines left out because they came after the analysis date. The world lends type, palette, density and one signature move (the call written as a headline). Controls stay standard Streamlit widgets.

Replaced the earlier Case File world on 2026-11-29 (re-roll, user chose this card).

## Palette

| Token | Value | Job |
| --- | --- | --- |
| `paper` | `#fbefe3` | Page ground (salmon newsprint) |
| `paper-deep` | `#f5e3d3` | Streamlit secondary background, table headers |
| `field` | `#fffaf5` | Input backgrounds |
| `ink` | `#2e2a27` | Text, section rules, masthead rule |
| `muted` | `#66605a` | Secondary text, labels, axis text |
| `rule` | `#d9c8b8` | Input borders, tab rule, footer rule |
| `rule-soft` | `#eadbcd` | Row dividers, chart gridlines |
| `teal` | `#0b6e78` | Theme primary: Run button, close line, links, active tab |
| `buy` / `hold` / `sell` | `#0a5e2a` / `#7a5300` / `#8f1d1d` | The signal word in the headline; each passes 4.5:1 on paper |
| `sma-fast` / `sma-slow` | `#b0642a` / `#a89c90` | SMA 20 / SMA 50; old heuristic and diagonal in the backtest chart |

Colour carries a job only: teal for action and data, the signal colour once in the headline.

## Type

- One family: Libre Franklin 400/500/600/800 (Google Fonts), fallback system-ui. Tabular lining numerals for figures.
- Headline 2.6rem/800, -0.02em, max 22ch (1.9rem on phones). Standfirst 1.1rem. Body 1rem. Notes and dateline 0.8-0.85rem. Section heads 0.8rem/800 uppercase, 0.04em tracking, 2px ink rule under.

## Components

- **Masthead**: brand left, edition line right, 1px ink rule.
- **Control bar**: company (ticker · name), research question, analysis date, Run analysis, in one row; stacks on phones.
- **Headline**: "{Company} rated {SIGNAL} at {n}% calibrated confidence", signal word in its colour.
- **Standfirst + dateline**: composite score, calibration basis, the no-edge rank IC; dateline names the as-of date.
- **Side column**: Committee scores (label, basis, bold score, weight), Filing citations (numbered, linked), After the date · not used (up to three headlines plus a count).
- **Chart**: transparent on paper, 2px ink top rule, teal close line.

## Layout

Max 1240px, 3.5rem top padding, sidebar hidden. Main 8 : side 4 columns under the headline; tabs follow. On phones everything stacks in reading order.
