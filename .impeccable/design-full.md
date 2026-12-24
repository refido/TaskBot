---
name: TaskBot GUI
description: Windows desktop console for running and checking TaskBot's automated LPG sales
colors:
  primary: "#3B6474"
  primary-hover: "#335766"
  primary-pressed: "#2B4A57"
  primary-tint: "#E3ECEF"
  primary-dark-mode: "#7FAFC0"
  primary-tint-dark-mode: "#24394A"
  primary-hover-dark-mode: "#467486"
  pane: "#F3F4F6"
  sidebar: "#FAFAFB"
  card: "#FFFFFF"
  card-border: "#E3E5E8"
  divider: "#E8E9EC"
  meter-track: "#E3E6E9"
  text: "#1C2329"
  text-dim: "#5B6670"
  text-faint: "#8A949C"
  pane-dark: "#131B24"
  sidebar-dark: "#17212B"
  card-dark: "#1F2B37"
  card-border-dark: "#2E3B48"
  text-dark: "#E8EDF1"
  text-dim-dark: "#A9B4BD"
  control-edge: "#7C8A96"
  control-edge-dark: "#687C8F"
  placeholder: "#E3E7EB"
  placeholder-dark: "#2E3C4A"
  good: "#127546"
  good-dark: "#63CC9A"
  warning: "#9A5C00"
  warning-dark: "#FFBD5C"
  failed: "#B8363F"
  failed-dark: "#FF878C"
  banner-warning: "#FFF4CE"
  banner-warning-dark: "#433519"
typography:
  page-title:
    fontFamily: "Segoe UI Variable Display, Segoe UI, sans-serif"
    fontSize: "26px"
    fontWeight: 600
    lineHeight: 1.2
  section-title:
    fontFamily: "Segoe UI Variable Display, Segoe UI, sans-serif"
    fontSize: "20px"
    fontWeight: 600
    lineHeight: 1.25
  card-title:
    fontFamily: "Segoe UI Variable Text, Segoe UI, sans-serif"
    fontSize: "16px"
    fontWeight: 600
    lineHeight: 1.3
  row-title:
    fontFamily: "Segoe UI Variable Text, Segoe UI, sans-serif"
    fontSize: "14px"
    fontWeight: 500
    lineHeight: 1.35
  body:
    fontFamily: "Segoe UI Variable Text, Segoe UI, sans-serif"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.45
  label:
    fontFamily: "Segoe UI Variable Text, Segoe UI, sans-serif"
    fontSize: "12.5px"
    fontWeight: 400
    lineHeight: 1.4
  mono:
    fontFamily: "Cascadia Mono, Consolas, monospace"
    fontSize: "13px"
    fontWeight: 400
    lineHeight: 1.4
rounded:
  control: "6px"
  card: "8px"
  pill: "999px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "24px"
  xxl: "32px"
components:
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.card}"
    rounded: "{rounded.control}"
    padding: "8px 20px"
    height: "36px"
  button-primary-hover:
    backgroundColor: "{colors.primary-hover}"
  button-secondary:
    backgroundColor: "{colors.card}"
    textColor: "{colors.text}"
    rounded: "{rounded.control}"
    padding: "8px 16px"
    height: "36px"
  nav-item:
    textColor: "{colors.text}"
    typography: "{typography.body}"
    rounded: "{rounded.control}"
    padding: "8px 12px"
    height: "36px"
  nav-item-selected:
    backgroundColor: "{colors.primary-tint}"
    textColor: "{colors.text}"
  setting-card:
    backgroundColor: "{colors.card}"
    rounded: "{rounded.card}"
    padding: "16px 20px"
    height: "64px"
  metric-card:
    backgroundColor: "{colors.card}"
    rounded: "{rounded.card}"
    padding: "16px 20px"
  input:
    backgroundColor: "{colors.card}"
    textColor: "{colors.text}"
    rounded: "{rounded.control}"
    padding: "6px 10px"
    height: "34px"
  dropdown:
    backgroundColor: "{colors.card}"
    textColor: "{colors.text}"
    rounded: "{rounded.control}"
    width: "220px"
    height: "34px"
  banner-warning:
    backgroundColor: "{colors.banner-warning}"
    textColor: "{colors.text}"
    padding: "8px 16px"
---

<!-- markdownlint-disable MD024 MD026 -- the DESIGN.md format repeats "Named Rules" and uses "Do:" headings -->

# Design System: TaskBot GUI

## Overview

**Creative North Star: "The Quiet Control Room"**

TaskBot GUI is the owner's control room for a machine that sells on their
behalf. It should feel like a well-made Windows utility, in the family of
ShareX 22.5 and Lenovo Legion Toolkit: a light grey pane, white cards with a
hairline border, one calm slate-teal accent, line icons, and plain labels.
Nothing decorates. Every pixel either reports a state the API returned or
offers an action the owner confirms.

Density is that of a desktop tool, not a web page. Status is read at a glance
from label–value rows, thin meters and coloured dots that always carry text.
Settings read as a column of cards, each with an icon and label on the left
and its single control on the right. Focused tasks (unlock, batch intake,
a confirmation) sit in one centred card, the way ShareX presents its hotkeys.

The engineering reference is `ytm-rs` (an egui 0.37 desktop app): one theme
module owns every token as a light/dark-aware function, one widgets module
owns the reusable painted primitives, every custom widget has an accessible
name and a focus ring, all visible text comes from a translation catalog, and
truncated text always offers its full value in a tooltip.

**Key Characteristics:**

- Light grey pane, white cards, one slate-teal accent; full dark mode.
- Labelled sidebar with line icons and a menu button, collapsible to an icon rail.
- Setting cards: icon and label left, one control right.
- Metric cards: label–value rows with thin meters where a denominator exists.
- Status is always a dot plus words, never colour alone.
- Indonesian and English with the same layout; nothing clips in either.

## Colors

A cool, near-neutral system with a single muted slate-teal accent and three
status colours reserved for state.

### Primary

- **Legion Slate-Teal** (`primary`): the primary button, the selected
  navigation item's marker, meter fills, toggles that are on, links and the
  focus ring. Hover deepens to `primary-hover`, pressed to `primary-pressed`.
  `primary-tint` is the selected navigation row and selected list row fill.
  In dark mode the accent lifts to `primary-dark-mode` for text, strokes and
  meters, and `primary-tint-dark-mode` for selected fills.

### Neutral

- **Pane Grey** (`pane` / `pane-dark`): the content area behind cards.
- **Sidebar White** (`sidebar` / `sidebar-dark`): the navigation column, a
  step lighter than the pane so the two read as separate regions without a
  heavy line.
- **Card White** (`card` / `card-dark`): every card, dialog and menu.
- **Hairline** (`card-border`, `divider` / `card-border-dark`): one-pixel card
  borders, row dividers inside cards and the sidebar group separators.
- **Ink** (`text`, `text-dim`, `text-faint` and their dark pairs): main text;
  secondary labels such as metric names and setting descriptions; counts,
  hints and placeholders.
- **Meter Track** (`meter-track`): the empty part of a meter.
- **Control Edge** (`control-edge` / `control-edge-dark`): the edge of fields,
  checkboxes and secondary buttons, at least 3:1 on a card and on the pane.
- **Placeholder** (`placeholder` / `placeholder-dark`): the bars of a skeleton.

### Status

- **Healthy Green** (`good` / `good-dark`), **Stale Amber** (`warning` /
  `warning-dark`) and **Failure Red** (`failed` / `failed-dark`) mark API,
  database, worker and run state, always as a dot followed by a word.
- **Notice Yellow** (`banner-warning` / `banner-warning-dark`): the full-width
  information banner (for example "Backend is not running" or "Settlement is
  off"), with an amber warning icon and ink text.

### Named Rules

**The One Accent Rule.** Slate-teal is the only hue that means "act here" or
"selected". Status colours never appear on buttons, and the accent never
signals health.

**The Words-With-Colour Rule.** Every coloured dot, meter or banner carries a
text label. A reader without colour vision loses nothing.

## Typography

**Interface Font:** Segoe UI Variable (with Segoe UI, then egui's bundled
font as fallback), loaded from the system like ytm-rs does.
**Mono Font:** Cascadia Mono (with Consolas) for run IDs, counts in tables,
key-like values and timestamps that are compared by eye.

**Character:** Windows-native and unshowy. Hierarchy comes from size and
weight steps, never from colour or capitals.

### Hierarchy

- **Page title** (600, 26px): one per page, above its first section
  ("Dashboard", "Settings"). Section headings inside a page use the same face
  at 20px/600 with 32px above them, as Legion's "Power" and "Graphics".
- **Card title** (600, 16px): metric card and focused-card titles; the
  right-aligned subtitle on a metric card uses `label` in `text-dim`.
- **Row title** (500, 14px): setting card labels, navigation labels, table
  headers.
- **Body** (400, 14px): sentences, values and table cells. Keep descriptive
  text under about 80 characters per line.
- **Label** (400, 12.5px): metric names, setting descriptions, hints and
  timestamps, in `text-dim` or `text-faint`.

### Named Rules

**The Sentence-Case Rule.** Labels and buttons use sentence case in both
languages. No all-caps labels; terms copied from the shop keep the shop's own
spelling.

## Layout

The window has three regions: a navigation column on the left, an optional
banner strip, and the scrolling content pane.

- **Sidebar:** start at 208px wide, resizable from 200 to 300px. Rows give
  way from 36 to 28px, and to 26px in the rail, so every page stays in view.
  Below 800px the default becomes a 56px icon rail. The header menu
  overrides this for the session. Each page keeps its accessible name.
- **Content pane:** use the available width with 20px padding, reduced to
  12px below a 1000px window width.
- **Metric grid:** use four columns from 1170px of pane width, two from
  560px and one below that. Pair operators with batches from 780px.
  Chart finished API runs by their end hour in WIB. Keep incomplete data
  labelled and show exact counts alongside progress meters.
- **Settings and Help:** pair related cards from 920px of pane width.
  Runs pairs summary and details from 1150px. Deduplicate shows two pairs in a
  row from 1300px.
- **Small window (720×520):** the column that opens or changes a row stays in
  view. Below 780px of table width, Batches and Runs move their later columns
  after it. A remembered sort and width follow the column, not its place.
- **Reading width:** explanations stop at 620px, forms at 640px and a single
  column of facts at 760px, however wide the window is.
- **Focused task:** one card, 480–640px wide, centred horizontally and placed
  at about a third of the pane height.
- **Banner:** full width of the pane, 36px high, at the bottom of the window
  for background notices (Legion) and at the top of the page for a notice
  about that page.
- **Rhythm:** a 4px base, used as 4, 8, 12, 16, 24 and 32. Inside cards,
  label–value rows are 26px apart; setting cards are at least 64px high.
- **Windows scaling:** every size is in logical pixels; check 100%, 125%,
  150% and 200%.

## Elevation & Depth

Flat with tonal layering. Depth comes from the pane, sidebar and card tones
plus a one-pixel hairline border; resting cards have no shadow. Only floating
surfaces (menus, dropdown lists, tooltips, modal dialogs) get a soft shadow.

### Shadow Vocabulary

- **Float** (`0 4px 16px rgba(0,0,0,0.12)`): menus, dropdown lists and
  tooltips.
- **Modal** (`0 12px 40px rgba(0,0,0,0.22)`): confirmation dialogs, together
  with a 40% black scrim over the window.

### Named Rules

**The Flat-At-Rest Rule.** If it does not float above other content, it has
no shadow.

## Shapes

Gently rounded, never pill-shaped except toggles and dots: controls at 6px,
cards and dialogs at 8px, and anything nested inside a card uses the card
radius less its inset so the curves run parallel (ytm-rs's menu-inset rule).
Borders are one pixel. Icons are Lucide line icons at 18px in navigation and
setting cards and 16px inside buttons, with a 1.5–2px stroke look.

## Components

Every component is a function in one shared widgets module, painted from the
theme module's tokens, with an accessible role and name and a visible focus
ring. A custom-painted widget without both is unfinished.

### Buttons

- **Shape:** gently rounded (6px), 36px high, icon optional on the left.
- **Primary:** slate-teal fill with white text; one per card or dialog, for
  the action the owner came for (Unlock, Queue run, Confirm).
- **Secondary:** card fill, hairline border, ink text, for everything else.
- **Danger confirmation:** secondary styling with `failed` text and icon; a
  destructive action is never a filled red button and always needs a
  confirmation dialog.
- **Hover / Focus:** fill deepens over 120ms; keyboard focus draws a 2px
  slate-teal ring 2px outside the shape. Disabled is 45% opacity, with a
  tooltip saying why.

### Cards / Containers

- **Corner Style:** 8px.
- **Background:** `card` on `pane`.
- **Shadow Strategy:** none at rest (see Elevation).
- **Border:** one-pixel `card-border`.
- **Internal Padding:** 16px vertical, 20px horizontal.

### Page title

`theme::page_title`: the name of the page at 26px with its actions beside it.
They wrap below the name in a narrow window. The reason for a disabled action
stands on a line below. Cards use `theme::title` at 20px for a section and at
16px for a card.

### Facts and counts

- **Facts** (`facts::show`, `list`, `group`): names in one column, each value
  right beside its name. A wide card gets a second or third column instead of a
  long gap. Long values wrap in their own column. IDs and paths are mono.
- **Counts** (`facts::counts`): figures that belong together, 18px under their
  names. They wrap. A screen reader hears "name value".
- **Changes** (`facts::changes`): one row for each field, before and after.

### Table

`table::show` for rows that share columns. The edge of a title drags, a small
arrow marks a sortable title, and the horizontal bar appears only when the
columns do not fit. A table without rows is not drawn: the page says so.

### Form row

`form::row`: names in one 190px column and the control right beside it. The
control moves below its name when less than 170px is left for it.

### Skeleton

`skeleton::table`, `card` and `lines`: still bars where rows and values will
stand, with a sentence such as "Loading…". Only before the first answer. A
refresh keeps the last data and says in words that it loads. Nothing moves, so
waiting adds no repaints.

### Setting card (signature)

Legion's row: an 18px line icon, then the row title with an optional one- or
two-line description in `label` text, and on the right a single control
(dropdown 220px wide, toggle, button, or a gear icon button that opens more).
The control column grows when a translated label needs more room, so text
never runs under the control (ytm-rs's `setting_row` behaviour). A row the
API refuses shows the reason under the title in `failed` text.

### Metric card (signature)

Legion's top row: card title left, a short subtitle right (for example the
operator name or "Today, WIB"), then label–value rows. A value with a known
denominator gets a 48×6px meter (track `meter-track`, fill `primary`, 3px
radius) right of the number. Missing values show an en dash, never zero.

### Focused card (signature)

ShareX's hotkey pane: centred icon and title, one sentence of explanation,
then a hairline and a list of rows separated by hairlines, each with a status
icon, a mono value column and a plain-text description. Used for unlock,
first-run setup steps, batch intake and confirmation summaries.

### Inputs / Fields

- **Style:** card fill, one-pixel `card-border`, 6px radius, 34px high.
- **Focus:** border becomes slate-teal plus the focus ring.
- **Error:** border and a message below in `failed`; the message says what
  to change.
- **Dropdowns:** the same box with a chevron at the right, 220px wide in
  setting cards.
- **Toggle:** 40×20px track, slate-teal when on, `meter-track` when off,
  white knob; announced as a checkbox with its label.

### Navigation

- **Expanded:** use a single clickable 36px row for each icon and label.
  Highlight the selected page with a tint and a 3px edge marker.
- **Rail:** centre icons with tooltips and accessible names.
- **Keyboard:** Tab moves through the rows in display order. Enter opens a page.
- **Brand:** the robot and mint check in `gui/src/ui/brand.rs` share one pixel
  grid across the window icon and the header.

### Status dot

An 8px dot followed by a word ("Healthy", "Stale", "Failed"), in the status
colour for the dot and ink for the word.

### Banner

Full-width strip in `banner-warning`, an amber 16px warning icon, one
sentence in ink, and at most one secondary action at the right. Dismissable
only when the condition is informational.

## Do's and Don'ts

### Do:

- **Do** keep every colour, radius, size and duration in one theme module as
  light/dark-aware functions, and every reusable widget in one widgets module
  (see `gui/src/ui/theme.rs` and `gui/src/ui/shell.rs`).
- **Do** give every custom-painted widget an accessible role and name and a
  focus ring, and check it with Windows Narrator.
- **Do** take every visible string from the translation catalog with English
  as the source and Indonesian beside it; test long text with a stretched
  pseudo-locale before calling a screen done.
- **Do** show the full value in a tooltip whenever text is truncated.
- **Do** keep transitions short (120–160ms, ease-out) and honour an
  animations-off preference.
- **Do** pick text colour on any fill by WCAG contrast (at least 4.5:1 for
  body text, 3:1 for icons and large text).
- **Do** follow the Windows light/dark setting when the theme is System.

### Don't:

- **Don't** use colour as the only carrier of state; always add the word.
- **Don't** add a second accent hue or use status colours on buttons.
- **Don't** put a shadow on a resting card or use gradients, glass or blur.
- **Don't** use filled red buttons; destructive actions are secondary buttons
  with red text behind a confirmation.
- **Don't** show a zero where the API returned nothing; show an en dash and,
  where useful, why.
- **Don't** hard-code a string, colour or size inside a page module.
