# Deploy the Lawi front end to Netlify through GitHub

This folder is a static site (no build step). Netlify publishes the folder as it is.

## 1. Fill in the settings (5 minutes)
- `assets/js/config.js`
  - `whatsappNumber`: digits with country code, e.g. `254700000000` (required: every WhatsApp button uses it)
  - `apiBase`: your Railway API address (now `https://api.lawitravel.com`). Empty = the site works alone and hands off to WhatsApp.
  - `contactEmail`: shown in the footer.
- `netlify.toml`: if your API address is not `https://api.lawitravel.com`, change it in `connect-src`.
- `privacy.html`: finish the bracketed items and have a lawyer review it, then remove the DRAFT banner.
- Photos: drop licensed photos into `assets/photos/` using the same names (`hero.jpg`, `maasai-mara.jpg`, `zanzibar.jpg`, `ghana.jpg`, `okavango.jpg`, `cape-town.jpg`). Until then the site shows the illustrations that are there now.

Check yourself (needs Python and Playwright, optional): `python tools/check_release.py` should print no blockers.

## 2. Put it on GitHub
```
git init -b main
git add .
git commit -m "Lawi front end"
git remote add origin https://github.com/<your-account>/<your-repo>.git
git push -u origin main
```
Use a **private** repository if you like; Netlify can read it.

## 3. Connect Netlify
1. Netlify, Add new site, Import an existing project, GitHub, choose the repository.
2. Build settings: **Build command** empty, **Publish directory** `.` (the repo's `netlify.toml` already says so).
3. Deploy. Every push to `main` now publishes automatically; other branches get preview URLs.
4. Domain settings: add `www.lawitravel.com` (and `lawitravel.com`), follow Netlify's DNS steps, and turn on HTTPS (Let's Encrypt).

## 4. Allow the site on the backend (Railway)
Set `LAWI_CORS_ORIGINS=https://www.lawitravel.com,https://lawitravel.com` (add your `*.netlify.app` address while testing). Without it the browser blocks the chat and form calls and the site falls back to WhatsApp.

## 5. Test after the first deploy
- Open the site, tap the menu on a phone, scroll up and down (the header hides and returns).
- Send a test enquiry and a chat message; confirm the lead reaches the operator webhook.
- Tap each WhatsApp button.
- Reload a missing page (`/nothing`) to see the friendly 404.

## Notes
- Security headers and the Content-Security-Policy are in `netlify.toml`. The site loads nothing from third parties; fonts are included in `assets/fonts/`.
- `tools/` and the docs are not served publicly (they return a 404 on Netlify).
- Deploy previews use another address: add it to the API's CORS list and to `connect-src` if you want the chat to work there.
