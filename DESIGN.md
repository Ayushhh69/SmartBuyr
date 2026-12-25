# Design: SmartBuyr

The locked system. Every Hallmark run reads this first and pages share it. Change it on purpose; the file is the rule.

Re-locked on 2026-12-25 from the earlier Brutal system (its stylesheets are kept for reference in `.hallmark/brutal-pass/`; its DESIGN.md was replaced by this file) because the owner asked, in their own words, for a design that is "aesthetic and minimalistic".

## System
- Genre: modern-minimal
- Shape of the first page: Index-First (a Counter hero: the paste-a-link box is the object), every other view an app screen
- Theme: Coral, taken quiet: its paper, ink, faces, radius and hairlines. Its stationery scene (textures, cast shadows, the desk) is left out on purpose.
- Axes: light/grotesk-sans/warm · posture: restrained

## Tokens
`frontend/src/tokens.css` is the source of truth. The roles:
```css
:root {
  --color-paper: oklch(97% 0.006 55);  --color-paper-2: oklch(94.5% 0.007 55);  --color-paper-3: oklch(91.5% 0.009 55);
  --color-cotton: oklch(98.8% 0.0045 80);  /* sheets: panels, inputs, secondary buttons */
  --color-ink: oklch(21% 0.012 38);  --color-ink-2: oklch(29% 0.013 40);  --color-muted: oklch(47% 0.013 45);
  --color-rule: oklch(87% 0.009 55);  --color-rule-2: oklch(81% 0.011 55);
  --color-accent: oklch(74% 0.125 30);  --color-accent-2: oklch(54% 0.165 29);  --color-accent-ink: oklch(21% 0.012 38);  --color-focus: oklch(54% 0.17 30);
  --color-board: oklch(22% 0.011 40);  --color-board-type: oklch(96.5% 0.006 70);  /* the one filled button */
  --font-display: "General Sans", ui-sans-serif, system-ui, sans-serif;  --font-body: var(--font-display);
  --font-outlier: "Geist Mono", ui-monospace, monospace;  /* figures in a column only */
  --radius-card: 8px;  --radius-input: 6px;  --radius-pill: 999px;  --rule-hair: 1px;  --shadow-card: 0 1px 2px oklch(20% 0.01 35 / 0.05);
}
```
The spacing scale, the type scale, the easings and the durations are the scaffold's and live in `tokens.css`. The home page uses the fluid heads; app screens use a fixed scale (1.728rem screen title, 1.2rem panel title).

## Rules of this system
- One accent, coral, and only for: the focus ring, a link underline on hover, and the lowest recorded price (its point on the chart and the marker on a range). Never a fill behind text, never a tag, never a figure in a list.
- The price is the largest thing on a product screen (6rem, weight 600; 4rem on a phone). Nothing else on that screen is set above 1.5625rem.
- Hairlines or nothing. A panel is one cotton sheet with a 1px edge; nothing sits inside another sheet.
- Head weight 600, sentence case. Labels are the body face a step smaller, never capitals. Status is an ink outline.
- Prices in a table column are Geist Mono; words and dates never are.
- A product without a photograph shows no empty frame.

## Controls
- Primary: ink board fill · 8px radius · 48px (40px on app screens with a 44px hit area; 64px for the home page link box)
- Secondary: cotton with a 1px edge · same radius and height
- A choice of a few: a groove (paper-3) with a cotton card on the chosen stop. Tabs: text with a 2px ink underline.

## Motion
- Character: still. Colour and a 1px press on buttons only; no reveal; under reduced motion everything ends at once.

## Exports
`tokens.css` in this project. Tailwind, DTCG or shadcn blocks are added here on request.
