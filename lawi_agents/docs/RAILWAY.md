# Deploying to Railway (production)

Two services in one Railway project: **Postgres** (Railway plugin) and **lawi-api** (this repo, built from the `Dockerfile`).
`railway.toml` already sets the build, the pre-deploy migration (`python scripts/init_db.py`) and the health check (`/readyz`).

## 1. Create the project
1. Push this folder to a GitHub repo. Railway: **New Project → Deploy from GitHub repo**.
2. **+ New → Database → PostgreSQL**.
3. Service **lawi-api → Settings → Networking → Generate Domain** (or attach `api.lawitravel.com` and add the CNAME at your DNS).

## 2. Generate secrets (run locally, store them in a password manager)
```
python scripts/gen_keys.py          # LAWI_CHECKPOINT_AES_KEY, LAWI_VAULT_KEY, LAWI_THREAD_PEPPER
python -c "import secrets; print(secrets.token_urlsafe(32))"    # LAWI_ADMIN_TOKEN
```
**Back up the three keys.** Losing the checkpoint or vault key makes encrypted conversations unreadable. Never change the pepper after launch (it maps phone numbers to threads).

## 3. Variables on lawi-api (Variables tab)
| Variable | Value |
|---|---|
| `LAWI_ENV` | `production` |
| `LAWI_MODE` | `referral` |
| `LAWI_DATABASE_URL` | `${{Postgres.DATABASE_URL}}?sslmode=require` |
| `LAWI_CHECKPOINT_AES_KEY`, `LAWI_VAULT_KEY`, `LAWI_THREAD_PEPPER` | from step 2 |
| `LAWI_ADMIN_TOKEN` | from step 2 (24+ characters) |
| `LAWI_PUBLIC_BASE_URL` | `https://api.lawitravel.com` (your final https URL) |
| `LAWI_CORS_ORIGINS` | `https://www.lawitravel.com,https://lawitravel.com` |
| `LAWI_LEAD_WEBHOOK_URL` | where consented leads are delivered to operators (required in referral mode) |
| `WHATSAPP_VERIFY_TOKEN` | any long random string you also enter in Meta |
| `WHATSAPP_APP_SECRET`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID` | from Meta (use a **System User permanent token**) |
| `WHATSAPP_REOPEN_TEMPLATE` | name of your approved template (recommended) |
| `TRAVELPAYOUTS_TOKEN`, `TRAVELPAYOUTS_MARKER` | optional; without the token you get tracked links but no prices |
| `LAWI_OPERATORS_JSON` | your licensed operators: `{"operators":[{"id":"KE-1","name":"...","countries":["KE"],"license_no":"...","license_expires":"2027-06-30","email":"...","specialties":["migration"],"sample":false}]}` (see `data/operators.TEMPLATE.json`). **Required**: production refuses sample operators |
| `LAWI_DESIGNER_TOKENS` | optional, one token per designer so the audit trail names who sent each quote: `{"Amina":"<24+ char token>","Joseph":"<token>"}`. `LAWI_ADMIN_TOKEN` keeps working as a shared fallback |
| `LAWI_CORS_ORIGINS` (designer desk) | add the designer site origin, e.g. `https://lawitravel-designer.netlify.app`, to the list above |
| `LAWI_ALERT_WEBHOOK_URL` | optional Slack-compatible URL for designer alerts |
| `WEB_CONCURRENCY` | `2` (default). Each worker holds up to `LAWI_PG_POOL_MAX` (10) DB connections |

The app **refuses to start** in production if a required value is missing or weak: read the deploy log for the exact list.
`LAWI_DEV` must be unset. `/docs` and `/openapi.json` are disabled in production.

## 4. Deploy
Push to the branch. Railway builds, runs the pre-deploy migration, starts the container and waits for `/readyz` before switching traffic.
Check: `curl https://<domain>/api/health` → `{"status":"ok","database":"ok",...}`.

## 5. Connect WhatsApp
Meta App → WhatsApp → Configuration: callback URL `https://<domain>/api/whatsapp/webhook` (or `/webhooks/whatsapp`), verify token = `WHATSAPP_VERIFY_TOKEN`, subscribe to **messages**.
Send a test message from a phone; you should get the intake greeting.

## 6. Load the knowledge base
The KB tables are empty. With the **public** Postgres URL (Railway → Postgres → Connect), locally:
```
export LAWI_DATABASE_URL='postgresql://...?sslmode=require' LAWI_ENV=development
python scripts/load_kb.py airlines data/kb_airlines_TEMPLATE.csv --dry-run
```
Every row needs `source_url` and `last_verified`. Until rows are loaded the bot says it has no verified answer.

## 7. Point the website at it
`lawi_site/assets/js/config.js`: `apiBase: "https://api.lawitravel.com"`. Redeploy the site.

## Operations notes
* **Database role:** Railway gives one owner role, so the app can alter its schema. For least privilege create `lawi_app` (see `sql/roles.sql`), run migrations with the owner URL in the pre-deploy command, and give the service the app role URL.
* **Backups:** enable Railway Postgres backups. The data includes encrypted checkpoints; back up the keys separately.
* **Retention:** run `python scripts/purge_threads.py` on a schedule (Railway cron service) per your privacy policy.
* **Scaling:** rate limits are per instance. If you run several replicas, limits apply per replica.
* **Rollback:** Railway → Deployments → Redeploy a previous build. The migration is additive and idempotent.
* **Secrets in logs:** the app never logs message text, names or phone numbers. Keep it that way if you add logging.

## Designer desk endpoints
The designer dashboard (Netlify) calls `/api/admin/handoffs`, `/api/admin/threads/{id}`, `/api/admin/quotes` (save, list, get), `/api/admin/quotes/{id}/file?format=pdf|image` and `/api/admin/quotes/{id}/send`. Quotes are stored encrypted; each send is written to the audit log.
