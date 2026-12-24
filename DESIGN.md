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

# Design System: TaskBot GUI

<!-- impeccable:design-map -->
Name: TaskBot GUI
Colors: primary: primary #3B6474; neutral: pane #F3F4F6; status: good #127546; neutral: card #FFFFFF; neutral: text #1C2329; status: warning #9A5C00; status: failed #B8363F (+1 more in the sidecar)
Fonts: Segoe UI Variable Display (page-title, section-title); Segoe UI Variable Text (card-title, row-title, body, label); Cascadia Mono (mono)
Type sizes: page-title 26px, section-title 20px, card-title 16px, row-title 14px, body 14px, label 12.5px, mono 13px
Spacing: xs 4px, sm 8px, md 12px, lg 16px, xl 24px, xxl 32px
Radius: control 6px, card 8px, pill 999px
North Star: "The Quiet Control Room"

Use slate-teal for actions and sentence case for labels. Resting cards are flat.
Reserve shadows for floating surfaces and modals.
Avoid gradients, resting shadows and status conveyed through colour alone.
Keep missing values distinct from zero. Give icon controls accessible names.
Use the system theme by default and keep keyboard focus visible.
Dashboard columns change at 560 and 1170 logical points of content width.
The menu button toggles the labelled sidebar and the 56-point icon rail.
Put names and values in facts, figures in counts, and rows in a table.
Keep a row's action in view: a small window moves the other columns after it.
Show a skeleton with words only before the first answer of the API.
Map: gui/src/ui/navigation.rs
Map: gui/src/features/dashboard.rs
Map: gui/src/ui/brand.rs
Components (19): Page title, Facts, Counts, Form row, Skeleton, Buttons, Setting card (signature), Metric card (signature), Focused card (signature), Navigation, Status dot, Banner, Primary Button, Secondary Button, Sidebar, Setting Card, Metric Card, Text Input, Notice Banner
Map: gui/src/ui/theme.rs
Map: gui/src/ui/components/
Map: gui/src/ui/shell.rs
Full: .impeccable/design-full.md (read a section when you need its detail)
