---
name: Simulhausen
description: Light and dark workspace for authoring agent scenarios and inspecting evidence.
colors:
  canvas: "#18181b"
  surface: "#202125"
  raised: "#292b30"
  control: "#303239"
  text: "#fafafa"
  secondary: "#d4d4d8"
  muted: "#a1a1aa"
  accent: "#ff4017"
  accent-text: "#ff5a3c"
  success: "#38c163"
  danger: "#ff6f66"
  warning: "#f59e0b"
  info: "#6ba1ff"
typography:
  body:
    fontFamily: "Geist Variable, system-ui, sans-serif"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.5
  evidence:
    fontFamily: "Geist Mono Variable, ui-monospace, monospace"
    fontSize: "0.84rem"
    fontWeight: 400
rounded:
  panel: "10px"
  input: "6px"
spacing:
  rail: "232px"
  panel: "22px"
components:
  primary:
    backgroundColor: "{colors.text}"
    textColor: "{colors.surface}"
    height: "36px"
  field:
    backgroundColor: "{colors.control}"
    textColor: "{colors.text}"
    rounded: "{rounded.input}"
---
## Overview

A three-segment radio control offers Light, Dark and System on the login screen and in the workspace navigation. System is the default and follows the operating system live. A manual selection is local to the browser. Both palettes use Simulhausen’s S mark and the same restrained red accent.

## Colors

The frontmatter records the dark palette. The paired values in admin-rust/resources/css/app.css define both palettes. In light mode, white panels sit on a cool gray canvas, and text and status colors deepen for contrast. Reserve the accent for identity and selection. Verdicts pair text with tinted badges. Blue indicates active work.

## Typography

Use Geist for dialogue and controls, Geist Mono for identifiers, durations and serialized evidence. Both ship with the image.

## Layout

From 768px the rail expands in the layout and pushes the content. The collapse button sits beside the wordmark. In the folded rail, hover or focus on the logo reveals the expand control. Phones use a drawer. Long identifiers wrap. Tables can scroll independently.

## Components

Use high-contrast primary buttons, bordered secondary actions and a visible focus ring. Show the selected criterion with its recorded evidence before the execution trace. A single check leads directly with its expectation and observation. Multiple checks use a bounded, filterable list. Show identifiers and downloads on demand and provide a copy action per identifier. Render small, flat record sets as a table. Retain the full check and raw snapshots for inspection. The implementation is in admin-rust/resources/css/app.css.

Tables group their title, controls, column headers and rows into one surface. Execution reports pair the check expectation with the actual observation, then align recorded calls to their relative times. Use dividers for related sections and disclosure for secondary data. Design references include [Carbon data tables](https://carbondesignsystem.com/components/data-table/usage/), [Primer action lists](https://primer.style/product/components/action-list/guidelines/) and [Langfuse tracing](https://langfuse.com/docs/observability/overview).

Keep the field label and its help button separate. Each help popover explains the input and gives an example. Creation starts in the visual editor. The import tab offers a drop zone, an explicit file chooser and the declaration reference.
