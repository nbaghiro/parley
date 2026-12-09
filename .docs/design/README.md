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
- `marlo-explorer.html` (2026-12-08): the marketing site and app screens in Marlo's design
  language (Inter Tight, ink and greys, hairline cards, the painted hero band). The options bar
  switches the screen, hero band and showcase, sidebar or rail, accent, corners, density and
  theme.
- `reference/wrangle/README.md` (2026-12-02): notes on wrangle.ai's design language and how it
  could map to Parley. The screenshots it lists were never saved, so only the notes are here.
