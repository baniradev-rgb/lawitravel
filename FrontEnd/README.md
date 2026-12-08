# Lawi Vacations & Safaris: website

A static site (no build step) built from the FrontEnd specification and your logo. Plain HTML, CSS and
JavaScript, ready for Netlify. It sets no cookies, loads nothing from third parties, and stores nothing.

## Run it
    python -m http.server 8000          # then open http://localhost:8000
    python tools/build_single_file.py   # optional: dist/lawi-single.html, the whole site in one file

## Folder
| Path | What |
|---|---|
| `index.html`, `privacy.html` | The pages (the privacy page is a **draft**) |
| `assets/js/config.js` | **Your settings**: WhatsApp number, API address, brand text |
| `assets/js/data.js` | **Your content**: personas, starter trips, budgets, FAQ, partner badges |
| `assets/css/styles.css` | Design tokens from the spec (colours, glass cards, radii, type) |
| `assets/js/app.js` | Persona switching, WhatsApp links, lead form, web chat widget |
| `assets/img/` | Logo (transparent), favicons, social image. Cut from your logo, clear of the AI badge and watermark |
| `assets/avatars/`, `assets/photos/persona-*.jpg` | Concierge portraits (AI-generated images, labelled "AI concierge" on the card). Replace if you choose other images |
| `assets/photos/` | **Empty**: add real, licensed photos (see the README.txt there) |
| `netlify.toml` | Security headers and a strict Content-Security-Policy |
| `tools/` | `check_release.py`, `smoke_test.py`, `build_single_file.py` |

## Set it up
1. `config.js`: set `whatsappNumber` (digits with country code, e.g. `254700000000`). Until then, every WhatsApp button shows a notice instead of a dead link.
2. `data.js`: replace each persona's `avatar`, add `priceFrom` and `verifiedOn` for each trip **only from operator rate sheets**, set `draft` to `false` once inclusions are confirmed, and add verified partners to `trust.partners` (with `"verified": true` and `"evidence"`).
3. Put photos in `assets/photos/`.
4. Finish `privacy.html` with a lawyer.
5. Run `python tools/check_release.py` until it says no blockers.

## Deploy on Netlify (see DEPLOY.md for the GitHub route)
Drag the folder (not the zip) onto Netlify, or connect a Git repository with publish directory `.`. Add `www.lawitravel.com` as the custom domain. `netlify.toml` applies the headers automatically.

## Header and menu
The header hides while a visitor scrolls down and floats back in as a rounded bar the moment they scroll up. On phones the hamburger opens a menu panel (tap the X, tap outside, press Esc or choose a link to close it). Styles are at the top of `styles.css` and the behaviour is `initNav()` in `app.js`.

## Connect the backend
`assets/js/config.js` has `apiBase` set to `https://api.lawitravel.com`. Change it if your Railway API uses another address, and change `connect-src` in `netlify.toml` to match. Set `apiBase` to `""` to run the site on its own (WhatsApp hand-off only, nothing stored).

The Python service in the agents project now provides both endpoints the site calls:
- `POST /api/web-chat` with `{session_id, persona, message, consent}`, answering `{replies: [...]}`.
- `POST /api/leads` with the form fields and `consent: true`. Without consent the server answers 422 and stores nothing.

On the Railway service set `LAWI_CORS_ORIGINS=https://www.lawitravel.com,https://lawitravel.com` (add any Netlify preview address you use). If the API is down or slow the chat switches to guided mode and the form offers WhatsApp instead; rate limits (429) and bad phone numbers (422) show a clear message.
Consented leads are delivered to `LAWI_LEAD_WEBHOOK_URL` (referral mode); web enquiries also raise a designer alert.
