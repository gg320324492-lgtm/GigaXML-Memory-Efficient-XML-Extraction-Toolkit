# GigaXML design tokens

This document is the contract behind the desktop (`src/gigaxml/gui/theme.py`) and web
(`web/static/src/styles.css`) palettes. The two surfaces share the same visual language:
cool white canvases, hairline borders, a teal accent and a teal-to-blue gradient. Tokens
are changed here and in the two implementations together; the regression checks in
`tests/unit/test_ui_v16_assets.py` fail if a colour drifts below the contrast floor.

## Colour tokens

### Light palette

| Token | Value | Role | Contrast on `--card` / `--bg` |
| --- | --- | --- | --- |
| `bg` | `#f6f9f9` | page canvas | — |
| `card` | `#ffffff` | cards, inputs, dialogs | — |
| `card2` | `#fbfdfd` | subtle inset surfaces | — |
| `line` / `line2` | `#e3ecec` / `#cfdcdc` | hairline / control borders | non-text UI |
| `ink` | `#0f1c1e` | primary text, primary button fill | 17.43:1 on white |
| `muted` | `#46595c` | secondary text | 7.38:1 on white, 6.98:1 on `bg` |
| `dim` | `#5c6f72` | tertiary text, captions, disabled text | 5.29:1 on white, 4.99:1 on `bg` |
| `acc` | `#0f766e` | accent text, focus, desktop primary fill | 5.47:1 with white |
| `acc2` | `#0b6f68` | accent hover, gradient start | 6.02:1 with white |
| `blue` | `#1d4ed8` (web) / `#3b82f6` (desktop decorative) | gradient end / links | web gradient end 6.70:1 with white |
| `warn` | `#92400e` | warning text | 7.09:1 on white |
| `bad` | `#b42318` | error text and borders | 6.57:1 on white |
| `danger` | `#b42318` | destructive border / hover fill | 6.57:1 with white |
| `danger_text` | `#b42318` | destructive outline label | 6.57:1 on white |
| `on_acc`, `on_danger` | `#ffffff` | text on accent / destructive fill | — |

### Dark palette

| Token | Value | Role | Contrast on `card #122023` / `bg #0d1719` |
| --- | --- | --- | --- |
| `bg` | `#0d1719` | page canvas | — |
| `card` | `#122023` | cards, dialogs | — |
| `card2` | `#16272a` | inset surfaces | — |
| `line` / `line2` | `#213638` / `#2d474a` | hairline / control borders | non-text UI |
| `ink` | `#e6f1f1` | primary text, primary button fill | 14.50:1 on `card` |
| `muted` | `#a9bdbd` | secondary text | 8.52:1 on `card`, 9.28:1 on `bg` |
| `dim` | `#7f9698` | tertiary text, captions, disabled text | 5.35:1 on `card`, 5.82:1 on `bg` |
| `acc` | `#2dd4bf` | accent text, focus | 10.27:1 with `on_acc #04120f` |
| `acc2` | `#5eead4` | accent hover / gradient start | 12.92:1 with `#04120f` |
| `blue` | `#60a5fa` | gradient end / links | 7.52:1 with `#04120f` |
| `warn` | `#f59e0b` (desktop) / `#ffb86b` (web) | warning text | ≥ 7:1 on `card` |
| `bad` | `#f87171` (desktop) / `#ff6b7a` (web) | error text | 6.04:1 / 6.08:1 on `card` |
| `danger` | `#dc2626` | destructive hover / fill | 4.83:1 with `on_danger #ffffff` |
| `danger_text` | `#f87171` | destructive outline label | 6.04:1 on `card` |
| `on_acc` | `#04120f` | text on bright accent/gradient | — |
| `on_danger` | `#ffffff` | text on destructive fill | — |

Every text/background pair used for body copy, captions, buttons and error labels meets
WCAG 2.1 AA (≥ 4.5:1); non-text focus and border indicators meet ≥ 3:1.

## Primary actions

- **Desktop light**: `QPushButton[kind="primary"]` uses the `ink` fill (`#0f1c1e`) with
  `card` text (`#ffffff`), 17.43:1. Hover keeps the ink fill and adds an accent border.
- **Desktop dark**: the same rule uses the bright `ink` fill (`#e6f1f1`) with dark `card`
  text (`#122023`), 14.50:1. This light-fill/dark-text inversion is intentional and matches
  the web dark primary button; it is not a drift.
- **Web light**: `.btn.primary` uses the gradient `#0b6f68 → #0f766e → #1d4ed8` with white
  text. The lowest stop is 5.47:1 (white on `#0f766e`).
- **Web dark**: `.btn.primary` uses `#2dd4bf → #5eead4 → #60a5fa` with `#04120f` text; the
  lowest stop is 7.52:1.
- **Accent buttons** (`kind="accent"`, sidebar active state) use `acc` fill with `on_acc`
  text: 5.47:1 light, 10.27:1 dark.
- Exactly one primary action is visible per header or dialog. Dialogs use the primary
  style for the safe affirmative action (Close on About/Shortcuts, Minimize on the close
  prompt) and never for two competing solid buttons.

## Destructive actions

- Destructive controls are **outline** buttons in the resting state: transparent fill,
  1px `danger` border and `danger_text` label (6.57:1 light, 6.04:1 dark). They are visually
  demoted relative to the primary action.
- Hover and pressed states fill with `danger` and switch to `on_danger` text: 6.57:1 light,
  4.83:1 dark (`#dc2626` with white). This is the only solid red state.
- Destructive actions never take the default focus. In dialogs the default and Escape
  button is the safe choice (`Cancel`, or `Close` on informational dialogs).

## Disabled controls

- Desktop: disabled buttons use `card2` fill, `line` border and `dim` text; they lose
  hover/pressed treatments and are removed from the focus order by Qt.
- Web: `:disabled` buttons keep their shape but drop to `opacity: .48`,
  `filter: saturate(.35)`, `cursor: not-allowed`, and lose transform/shadow/hover lift.
  The primary gradient remains recognisable but visibly inert; disabled controls never
  respond to hover.

## Focus rings and dialogs

- Desktop focus is a 2px solid ring in `acc` (buttons, inputs, combos), `danger_text` on
  destructive buttons, or `acc2` on default primary buttons. The ring is drawn inside the
  control with the padding adjusted so nothing shifts.
- Web focus uses `:focus-visible` outlines in `--acc` with a 2px ring and 2px offset;
  inputs use an accent border plus a soft 3px ring. Invalid inputs switch both to `--bad`.
- Dialogs are compact modals in the 420–560 logical-pixel band (460 px for prompts, 500 px
  for About/Shortcuts). Text wraps in a single left-aligned column, the default focus and
  Escape go to the safe button, and button labels are localised.

## Typography and density

- UI text is 13px desktop / 12.5–13px web; captions and axis labels never drop below 11px
  (the web memory chart uses 11px axis labels with `--chart-axis #a3b9bb` on dark).
- Dialog and toast surfaces use the same `card` background and `line` border as content
  cards. Toasts are capped at 360px wide, pinned to the top-right content corner, show at
  most three at once and queue the rest.
- Long paths use a middle-ellipsis display while the full value stays in the field and its
  tooltip; a copy button sits beside each path field.
- Empty states share one component (icon, title, description, primary CTA, hint) and web
  descriptions are limited to 360px with balanced wrapping to avoid one-word last lines.
