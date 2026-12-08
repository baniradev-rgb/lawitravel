# Lawi designer desk (Netlify)

Static site: `index.html`, `config.js`, `netlify.toml`, `robots.txt`. No build step.

## Deploy
1. Deploy the backend update to Railway first (needs Pillow and the new `/api/admin/quotes` endpoints).
2. In `config.js` set `apiBase` to your API, e.g. `https://api.lawitravel.com`. Empty = demo mode (sample data, nothing saved or sent).
3. In `netlify.toml` change `connect-src` in the Content-Security-Policy to the same API address.
4. On Railway add this site's origin (e.g. `https://lawitravel-designer.netlify.app`) to `LAWI_CORS_ORIGINS`, and create designer tokens (`LAWI_DESIGNER_TOKENS`).
5. Drag this folder onto the lawitravel-designer project in Netlify (Deploys tab) or deploy with the CLI.

## What is new
Save quotes (versioned, drafts editable, sent quotes become a new version), preview PDF and image, send either by WhatsApp or download, saved-quote history, consent check with logged override, designer sign-in.
Totals are recalculated by the server, so the PDF always matches the stored quote.
