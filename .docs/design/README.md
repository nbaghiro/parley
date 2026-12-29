# Design references

The two mockups the web app was built from, plus two later references below. Open them at http://gallery.parley.localhost, or as
files in a browser. Both load `data.js`, the invented sample data they share, so keep the three
files together.

| File | Use it for | Superseded parts |
|---|---|---|
| `d2-parley-focus.html` | Layout: the 232px sidebar, the 720px conversation column, cards in the thread, the slide-over and the candidate sheet | Its own colour palette and the third "warm" skin; colour comes from d8 |
| `d8-parley-topbar.html` | Colour and type: the light and dark tokens in `web/src/ui/tokens.css` match it | Its layout, which has no sidebar |

The shipped app has moved on in places neither mockup shows: the sidebar collapses to a 60px
rail, there's a phone layout, and screens such as People and Activity were designed in code.
`data.js` still names three agents and reads `window.SW`, left from an earlier direction; it's
sample data only.

Later references:

- `app-explorer.html` (2026-12-02): a standalone page for comparing layout options on the
  app's tokens: navigation (sidebar, rail or top bar), column width, how a person opens, the
  search and Needs you views, density, and light or dark.
- `app-studio.html` (2026-12-10): the signed-in app's main screens (Today, Needs you, a search,
  People, a person, Ground rules) with demo content after the demo.outreach account, to try
  looks before changing the app. Five frames (sidebar as built, inset panel, landscape, rail and
  list, top bar), four page arrangements (one column, column and side panel, list and detail,
  board) and finer choices: card surface and headers, title size, sidebar tone, accent, button
  shape, serif messages, tabs, corners, density and dark mode. Recipes set several at once.
  Approve and skip work with undo, `[` and `]` cycle frames, 1 to 6 pick a screen, `\` hides the bar.
- `marlo-explorer.html` (2026-12-08): the marketing site and app screens in Marlo's design
  language (Inter Tight, ink and greys, hairline cards, the painted hero band). The options bar
  switches the screen, hero band and showcase, sidebar or rail, accent, corners, density and
  theme.
- `product-explorer.html` (2026-12-07): six real pages (Today, a search, Needs you, People, a
  person, Activity) with the shared demo data, in four presentation styles: Conversation (what
  ships), Workbench (three panes), Board (pipeline columns) and Briefing (a morning paper). The
  themes stay close to the current tokens: warmer or cooler greys, a sage or clay accent, more
  contrast, plus light and dark, three type pairings, corner radius and density. Approve and
  skip work, `[` and `]` switch styles, and `\` hides the options bar.
- `marketing-explorer.html` (2026-12-07): the home page in five layouts (Centred as built, Split,
  Editorial, a tabbed Product tour and Showcase, with the app and a phone on a sky backdrop) plus
  the pricing page in each. Four headline options, and the same theme, mode, heading font and corner choices as the product explorer. The copy comes
  from `web/src/screens/marketing` and `lib/site.ts`, so it only claims what the product does.
- `reference/wrangle/README.md` (2026-12-02): notes on wrangle.ai's design language and how it
  could map to Parley. The screenshots it lists were never saved, so only the notes are here.
