# Lawi HTTP service: run it, connect it, go live

A FastAPI service that connects WhatsApp to the Lawi agents. The website stays a static Netlify page; the
traveler clicks a button, lands in WhatsApp, and everything after that happens here.

    Netlify site --(wa.me link)--> WhatsApp --(Meta webhook)--> THIS SERVICE --> agents + Postgres
                                                                   |-> designer console (API/CLI)
                                                                   |-> partner operator (lead webhook)

## Two modes (set `LAWI_MODE`)

| | `referral` (default) | `full` |
|---|---|---|
| Matches the website's promise | **Yes**: "we connect you with licensed partner operators, who confirm prices and availability" | No: Lawi acts as the seller |
| After the designer approves | Traveler sees an **estimate range**, is asked **YES to share details**, then an operator gets a **lead** | Traveler gets a quote, pays a deposit, supplier holds are placed |
| Holds, payments, traveler documents | **Never.** Switched off in code (workflow disabled, endpoints return 404, graph never routes there) | Enabled (secure form, payment webhook) |
| What is shared with the operator | Only what the traveler agreed to (name, WhatsApp number, email if given, dates, group, budget, interests, style, where they travel from and passport country). Never medical details or documents | n/a |

Choose `full` only after a lawyer confirms you may sell travel in each country. The default is safe.

## Try it locally in five minutes (no Meta account needed)

    pip install -r requirements-service.txt
    python scripts/run_dev.py --pg              # dev server, fake WhatsApp, throwaway Postgres (omit --pg for in-memory)
    python scripts/simulate_whatsapp.py         # in a second terminal: chat as a traveler
        ...answer the questions, then type:  /queue   /approve   Yes, connect me   /leads

The simulator signs messages exactly like Meta, so it exercises the real signature check, duplicate protection
and queues. `/approve` acts as the designer. The designer CLI works against any running service:

    export LAWI_API_URL=http://127.0.0.1:8000 LAWI_ADMIN_TOKEN=dev-admin-token-change-me-123456
    python scripts/review_cli.py queue | show THREAD | approve THREAD [notes] | reject THREAD notes
                                | reply THREAD text... | resolve THREAD | leads | retry LEAD_ID

## Endpoints

| Endpoint | Purpose |
|---|---|
| `GET /webhooks/whatsapp` | Meta verification handshake |
| `POST /webhooks/whatsapp` | Inbound messages. HMAC signature checked on the raw body; answered at once, processed in the background |
| `GET /admin/queue`, `GET /admin/threads/{id}` | Work for people: plans to review, handoffs, delivery failures, errors, opt-outs |
| `POST /admin/threads/{id}/decision` | `{designer_approved, notes, senior_approved}` |
| `POST /admin/threads/{id}/resolve`, `/reply` | Hand a handoff back to the assistant, or write to the traveler as a person |
| `GET /admin/leads`, `POST /admin/leads/{id}/retry` | Referral leads (decrypted for admins) and retry |
| `POST /webhooks/payments`, `GET/POST /forms/traveler/{token}` | **Full mode only** (404 in referral mode) |
| `GET /healthz`, `GET /readyz` | Liveness; readiness (checks the database schema) |
| `GET /dev/outbox` | Only when `LAWI_DEV=1` |

All `/admin` calls need `Authorization: Bearer $LAWI_ADMIN_TOKEN`. The API docs page is off in production.

## Configuration (environment variables)

| Variable | Needed | Notes |
|---|---|---|
| `LAWI_MODE` | no | `referral` (default) or `full` |
| `LAWI_ENV` | prod | `production` turns on strict validation (no dev mode, https, secrets present, no sample operators, Postgres required) |
| `LAWI_DATABASE_URL` + keys | prod | See `docs/POSTGRES.md`: `LAWI_CHECKPOINT_AES_KEY`, `LAWI_VAULT_KEY`, `LAWI_THREAD_PEPPER` |
| `WHATSAPP_VERIFY_TOKEN` | prod | A string you choose; you type the same one into Meta's webhook setup |
| `WHATSAPP_APP_SECRET` | prod | From your Meta app; verifies `X-Hub-Signature-256` |
| `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID` | prod | To send replies |
| `WHATSAPP_GRAPH_VERSION` | no | Default `v21.0`: **check Meta's current version** |
| `WHATSAPP_REOPEN_TEMPLATE` | recommended | Name of an approved template, used when a reply is sent after the 24 hour window closes |
| `LAWI_ADMIN_TOKEN` | prod | At least 24 characters |
| `LAWI_PUBLIC_BASE_URL` | prod | `https://api.lawitravel.com` |
| `LAWI_LEAD_WEBHOOK_URL` | prod (referral) | Where leads are POSTed; see below |
| `LAWI_ALERT_WEBHOOK_URL` | recommended | Slack-compatible URL; alerts contain **no** traveler details |
| `LAWI_CORS_ORIGINS` | if the site calls the API | `https://www.lawitravel.com` |
| `LAWI_AD_MARKETS` | optional | JSON: click-to-WhatsApp ad `source_id` to market, e.g. `{"AD-123":"B"}` |
| `LAWI_RATE_LIMIT_PER_MIN` | no | Default 20 per sender |
| `LAWI_OPERATORS_FILE` | prod | JSON registry of licensed operators (template: `data/operators.TEMPLATE.json`) |
| `LAWI_FORM_SECRET`, `LAWI_FORMS_BASE_URL` | full mode | Signs and hosts the secure traveler form |

Market is chosen from the ad (`LAWI_AD_MARKETS`), then the phone prefix (+254, +27, +255, +256, +250, +260 mean the regional market C), then `LAWI_DEFAULT_MARKET`.

## Going live: checklist

1. **Operators.** Copy `data/operators.TEMPLATE.json` to `data/operators.json` and enter your real partner operators with licence numbers and expiry dates, after verifying each licence with its regulator (playbook Part 3). The service refuses to start in production with sample entries or expired licences.
2. **Lead delivery.** Point `LAWI_LEAD_WEBHOOK_URL` at something you control (an email service, Zapier or Make flow, or your CRM). It receives `{"operator": {id, name, email, whatsapp}, "lead": {lead_id, name, whatsapp, email, dates, adults, children_ages, budget_pp, currency, interests, style, travelling_from, passports, suggested_plan, estimate_per_person, note}}` and should email or message the operator and reply 2xx. Failures are queued for a person and can be retried (`retry LEAD_ID`). Operators should dedupe on `lead_id`.
3. **Host.** Deploy to a host that runs Python and keeps processes alive (Render, Fly.io, Railway, Cloud Run, or a VPS), with managed Postgres over TLS. Run `python scripts/init_db.py` as a release step, then start `uvicorn lawi.service.app:app_factory --factory --proxy-headers`. A template `Dockerfile` is included (untested).
4. **DNS.** Point `api.lawitravel.com` at the host. Meta and any payment gateway call this address directly, not through Netlify.
5. **Meta setup** (verify each step in Meta's current docs): create a Meta developer app and add WhatsApp; add a business phone number; create a permanent access token (system user); in the app's WhatsApp configuration set the callback URL to `https://api.lawitravel.com/webhooks/whatsapp` with your verify token, and subscribe to `messages`; copy the app secret; create and get approved the reopen template; complete business verification and display-name approval as Meta requires. Test first with Meta's test number.
6. **Designers.** Set `LAWI_ALERT_WEBHOOK_URL`, give designers the CLI (or build a screen on the admin API), and agree response times: travelers wait on every plan.
7. **Pilot** with a closed group before promoting the number (`docs/PILOT_PLAN.md`).

## Changes to make on lawitravel.com (Netlify)

- **Replace the `#` WhatsApp links** (the fetched page showed placeholders) with `https://wa.me/<number without +>?text=<URL-encoded message>`. Use one number for all entry points.
- **Nothing else is required.** The site does not call the service. If you later add a web form that calls the API, add the site to `LAWI_CORS_ORIGINS`, and you may proxy `/api/*` to the backend in `netlify.toml` with a redirect rule using `status = 200`. Keep webhooks on the API subdomain.
- **Privacy policy.** It currently says the website stores nothing, which stays true for the website. Add, with your lawyer: that conversations are processed and stored in a database (where, and with which hosting provider); that an AI provider and WhatsApp/Meta process messages; how long you keep them; that details are shared with a partner operator **only when the traveler agrees** (the service asks for YES and lists the fields); that travelers can type STOP or contact you to have details removed; and fill in the "Last updated" date, which is still a placeholder.
- **Wording.** The site says "Lawi Vacations and Safaris" while prompts and scripts say "Lawi Travel": pick one.
- **Scope.** The site names Kenya and Tanzania. Only Kenya templates exist today, and operators are matched on country.

## WhatsApp's rules for AI

As of Meta's current terms, general-purpose AI assistants are barred from the WhatsApp Business API, while a task-specific service (customer service, bookings) that uses AI behind the scenes is the permitted pattern. This service is built for that: it plans trips, declines to be a general assistant, discloses it is AI in the first message, and hands to a person whenever needed. The terms have been changing (including regulatory action), so re-read Meta's Business Solution Terms before launch and keep the assistant on travel.

## What the service protects

Signed webhooks (raw-body HMAC, constant-time compare); duplicate deliveries processed once, across instances; per-conversation locking in Postgres; rate limiting per sender; STOP honoured; card and passport numbers removed before anything is stored; logs carry only short ids (tests fail if names, numbers or message text appear); admin token on every admin route; no input echoed in validation errors; strict CORS; security headers; leads encrypted at rest; messages sent to a traveler while a person is reviewing are held for that person instead of being fed to the agents.

## Not done, and known limits

- **Not tested against Meta.** The WhatsApp client's requests are tested against a mocked transport only. Test with Meta's sandbox number before real travelers.
- **A crash after the 200 reply can lose a message.** Processing runs in a background task after Meta gets its answer; if the process dies at that moment, Meta will not retry. A durable job queue (for example Postgres-backed) is the next step if that matters to you.
- **No voice notes** (a polite reply asks the traveler to type) and no images.
- **No designer web screen**: an API and a terminal CLI only.
- **One trip per phone number.** `LAWI_CASE_NUMBER` is global; there is no "start a new trip" flow yet.
- **Message order** for several quick messages in a row is not guaranteed.
- **Rate limiting is per instance** (in memory).
- **Agent "brains" are still deterministic code and supplier data is mock**, as in the main README. In referral mode the estimate comes from placeholder rates, so do not show real travelers numbers until real operator rates are loaded.
- **Lead delivery** is a generic webhook. Email or WhatsApp delivery to operators needs a sender you choose (operator WhatsApp messages outside the 24 hour window need approved templates).
- The Dockerfile and the sketch in `docs/POSTGRES.md` are untested templates.
