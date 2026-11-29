# Design

The Case File: every analysis is a dated case file. Evidence filed before the as-of stamp is admitted; anything later is sealed and shown struck through, never hidden. The world lends type, palette, density and one signature move (the red as-of stamp). Layout, navigation and controls stay standard Streamlit.

## Palette

| Token | Value | Job |
| --- | --- | --- |
| `paper` | `#f5f6f3` | Page ground (cool, never cream) |
| `surface` | `#ffffff` | Tables and chart panels |
| `manila` | `#e2c78d` | Side rail (the folder) and text selection |
| `manila-edge` | `#b99a5b` | Rail border, input borders in the rail |
| `manila-tab` | `#d4b574` | The CASE FILE tab |
| `manila-ink` | `#5a4521` | Labels and notes on manila |
| `field` | `#fbf7ec` | Input background in the rail |
| `ink` | `#1d2433` | Text, primary button, header rule, active tab |
| `muted` | `#56607a` | Secondary text, axis labels |
| `rule` | `#d7dbd2` | Table and panel borders |
| `rule-soft` | `#eceee8` | Row dividers, grid lines, secondary background |
| `carbon` | `#2f4b8f` | Data series, score bars, theme primary |
| `stamp` | `#c2362f` | The as-of stamp only |
| `sealed` | `#8b90a0` | Sealed (post-date) evidence |
| `buy` / `hold` / `sell` | `#1f6b45` / `#7a5300` / `#8f1d1d` | Signal word; each passes 4.5:1 on paper |
| `sma-fast` / `sma-slow` | `#a06a1c` / `#9aa3b5` | SMA 20 / SMA 50, old-heuristic and diagonal in the backtest chart |

Rules: stamp red marks the as-of date and nothing else. Colour appears only where it carries a job: folder, data, signal, seal.

## Type

- UI: Archivo 400/500/600/800 (Google Fonts), fallback system-ui.
- Figures, dates, tickers, file labels: IBM Plex Mono 400/500, tabular numerals.
- Scale: company 2.1rem/800, signal word 3.25rem/800, odds 1.6rem, body 1rem, notes 0.9rem, labels 0.75rem uppercase 0.08em tracking.

## Components

- **Rail**: brand, CASE FILE tab, uppercase manila-ink labels, field-coloured inputs, ink "Open case" button, admission note.
- **Case header**: company name and `TICKER · sector` mono meta on the left; the stamp on the right (3px stamp-red border, mono caps, rotated -3deg); 2px ink rule below.
- **Verdict**: signal word in its signal colour, calibrated odds, composite in mono, honest note including the backtest's rank IC.
- **Exhibits table**: white, hairline rules, no vertical borders, fixed columns (agent 48% / score 32% / weight 20%), carbon score bars.
- **Sealed table**: post-date headlines struck through in `sealed`, date and source in mono, SEALED tag; at most two rows plus a count.
- **Charts**: white panel, 1px rule border, 6px radius, carbon close line, no mode bar.

## Layout

Wide page, max 1280px content, 4.5rem top padding to clear Streamlit's header. First viewport: columns 5:7, verdict and exhibits left, chart then sealed list right. Summary, freshness line (mono) and tabs follow. On phones the rail collapses and the stamp drops under the company name.
