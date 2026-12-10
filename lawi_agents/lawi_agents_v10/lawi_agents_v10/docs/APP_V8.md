# app-v8 additions

What the `app-v8` spec asked for, where it lives, and where this build deliberately differs.

| Spec item | Where | Notes |
|---|---|---|
| `check_prompt_safety()` | `lawi/safety.py` | Regex gate on WhatsApp and web chat: medical doses, card/passport numbers, prompt leaks, injections. Logs the category only. |
| 5 personas, `concierge_router_node` | `lawi/personas.py`, `graph.py` | Keyword routing sets `active_persona` (kito, amani, nia, lelato, thandi). `lerato` is accepted as an alias. |
| `should_route_to_flight_agent` | `graph.py` | Conditional edge from the router. While the traveler is answering intake questions only questions/strong flight words divert, so "we will fly into Nairobi" does not hijack the flow. |
| `FlightLogisticsAgent` | `lawi/flight.py` | DATV pointers (LHR, FRA, DXB, ADD), 15 kg soft-bag bush rules (airlines table first), Travelpayouts prices + tracked links + FTC text. |
| `AgentState` fields | `lawi/state.py` | `active_persona`, `traveler_passport`, `flight_intent_detected`, `flight_query`, `flight_response`, `affiliate_url`. |
| `db_helpers.py`, 11 tables | `lawi/db_helpers.py`, `sql/kb_schema.sql` | `PgDb` and `MemoryDb`. `init_db.py` creates the tables. `scripts/seed_kb_xlsx.py` loads the one knowledge-base workbook (`data/lawi_travel_knowledge_base.xlsx`); `scripts/load_kb.py` still loads single CSVs. Both refuse verified rows without a source and date. |
| `db_save_lead` consent gate | `db_helpers.save_lead` | Raises unless `consent is True`. WhatsApp: asked after a booking/quote request; only YES stores. |
| `human_active` + `handoffs_log` | `service/runner.py` | Booking or quote intent pauses the bot, logs a redacted handoff, alerts designers, asks the storage question. |
| PDF quote on resolve | `lawi/pdfquote.py`, `whatsapp.send_document` | The designer supplies every figure; the PDF refuses a total that does not match, a missing expiry, or a past date. If WhatsApp cannot deliver (e.g. 24 h window closed) the handoff stays open. |
| 15 endpoints | `service/app.py` | See below. |

## Endpoints

`GET /`, `GET /api/health` · `GET /api/flights/estimate` · `GET /api/kb/{destinations,hotels,experiences,transfers,airlines,car-rentals}` ·
`POST /api/chat` (also `/api/web-chat`, the path the website's `config.js` uses) · `POST /api/leads` (website contact form) ·
`GET|POST /api/whatsapp/webhook` (alias of `/webhooks/whatsapp`) · `GET /api/admin/handoffs` · `GET /api/admin/threads/{id}` ·
`POST /api/admin/handoffs/{thread_id}/resolve` · `GET /api/prompts/{persona}`. Admin routes need `Authorization: Bearer <LAWI_ADMIN_TOKEN>`.

Website: set `apiBase` in `assets/js/config.js` to the API URL and add the site origin to `LAWI_CORS_ORIGINS`.

## Deliberate differences from the spec

* **`/api/prompts/{persona}` is admin-only.** A public prompt endpoint contradicts the prompt-leak rule.
* **Public KB endpoints hide `commission_note`, `contact`, `partner`, `booking_link`.** Those are internal.
* **Web chat is a small LangGraph, not the full intake.** It answers from KB rows, hands flights to the flight agent and hands booking intent to a human. Full intake, estimates and operator referral run on WhatsApp, where we have the traveler's number.
* **No hard-coded visa lists.** DATV rules change monthly. The agent gives the hub rule, the official link and a review flag. Put nationalities **you verified on gov.uk** in a JSON file (`LAWI_DATV_WATCHLIST`) to raise the warning to "may need".
* **Persona names overlap** with the earlier market personas (Amani, Nia, Lerato). Market persona stays in `persona`; the spec's regional ambassador is `active_persona`. Decide whether to merge them.

## Honest limits

* `leads_register` and `handoffs_log` store the WhatsApp number and name in plain columns, as the schema defines. Restrict the DB role, use disk encryption, or ask me to encrypt those columns.
* Handoffs are logged before the storage question is answered (spec 7.3, to reach a designer). Only a redacted summary is kept; STOP deletes it.
* Travelpayouts calls follow the public Data API docs (`/aviasales/v3/prices_for_dates`, `X-Access-Token`). I could not call it live from here. Prices are cached search data: always shown as indicative. Check the current docs and your marker before launch.
* Rate limits are per instance and keyed on the client address; run uvicorn with `--proxy-headers` behind Railway.
* The KB tables ship **empty**. Nothing is invented: until you load verified rows the bot says it has no verified answer and offers a designer.
* Tests ran against Postgres 16 through `LAWI_TEST_DATABASE_URL`. `test_app_role_can_run_the_service_but_cannot_change_the_schema` needs a non-superuser connection and fails if you point the tests at a superuser.
