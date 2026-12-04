# Design references

The two mockups the web app was built from. Open them at http://gallery.parley.localhost, or as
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
