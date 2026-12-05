# Wrangle: design reference

Screenshots of wrangle.ai, taken 2026-12-02, and notes on its design language. They're kept as
a reference for colour, background effects and app polish. Parley keeps its own layout, type and
voice. The trial page that applied it (d9) wasn't kept.

## Screenshots

| File | What it shows |
|---|---|
| `01-home-hero.png` | Hero: headline, composer, mode chips and the green wash in a rounded frame |
| `02-home-agents-collections.png` | Feature pair: an agent chat card on a green wash, a people table on a blue wash |
| `03-home-sequences.png` | Sequence step card with variable chips, on a pink wash |
| `04-home-feature-grid.png` | Six feature tiles: tinted icon squares on a faint grid |
| `05-home-product-shot.png` | The full app in a window on a green wash, with four product cards below |
| `06-sourcing-empty.png` | Sourcing start: greeting and composer, with the "Sourcing over" picker |
| `07-sourcing-results.png` | Sourcing results: summary, candidate card with criteria, profile panel |
| `08-outreach-editor.png` | Sequence editor: variable chips and an AI instruction highlighted in blue |
| `09-outreach-inbox.png` | Inbox: thread list with "Needs Response" tags, a thread and the reply box |
| `10-outreach-sequences-enrichment.png` | Sequences and enrichment cards, each with an app shot on a blue wash |

## The design language

**Base.** Near-white throughout. Section panels are a light grey (about `#f5f5f5`) with large
radii (20 to 28px), and white cards sit inside them. Text is near-black, secondary text a mid
grey. The type is a neutral grotesk; display sizes are set tight (negative tracking) and large.

**Colour comes from washes, not from the UI.** Every bit of strong colour is a soft, heavily
blurred gradient field behind something: green behind the hero and the agents card, blue behind
tables and the inbox, pink and peach behind sequences. A wash fills a rounded frame and bleeds
off its edges, and a white product surface sits on top. The interface itself stays almost
entirely neutral.

**Each area has a hue.** Green for agents and sourcing, blue for collections, inbox and
enrichment, pink for sequences. The feature grid repeats the idea with tinted icon squares:
green, blue, purple, amber, red and teal, each a pale tint with a saturated glyph.

**Status is tinted.** Stage pills use a tinted background with coloured text: amber for
Interviewing, pink for Replied, teal for Contacted. "Needs Response" is small blue text. The fit
score is a green outlined pill.

**Writing aids are colour-coded.** Variables (First name, Company) are amber chips inside the
text. An AI instruction inside a template is highlighted in blue.

**App chrome.** Dense and tool-like: a sidebar with keyboard hints (⌘K, ⌘/), bordered icon
buttons, a credits counter, breadcrumbs, three panes on sourcing. Small eyebrow labels in caps
with an icon ("AGENTS", "COLLECTIONS"). Feature tiles use a faint grid background and a stacked
card behind the main one.

**What we shouldn't take.** The coloured dots beside sidebar agents, the density of the
three-pane sourcing screen (Parley's Focus layout is deliberately calmer), and the green brand
itself. We take the mechanics: washes behind key surfaces, tinted status and icon tiles, and
colour-coded writing aids.

## How it maps to Parley

| Wrangle | Parley trial |
|---|---|
| Washes behind hero and product shots | A wash behind the Today greeting, each search header, the person header and the marketing hero (Off, Soft, Vivid) |
| A hue per area | A brand theme (Slate, Sage, Harbor, Rose) plus a fixed set of semantic tints |
| Tinted stage pills | Pipeline stages each get a tint: Found grey, Approved blue, Contacted teal, Replied violet, Interested amber, Handed off green |
| Tinted icon squares | Decision cards, timeline events and searches in the sidebar carry tinted icon tiles |
| Variable and instruction chips | Variables in drafts use the existing highlight; the Guard's note uses amber |
| Grey panels with white cards | The Layered surface: a soft page with white cards |

## Adding the screenshots

The originals were pasted into the conversation from macOS's screenshot capture folder, which
Claude Code can't read. Save them into this folder with the names above.
