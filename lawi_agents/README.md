# Lawi Travel agents (LangGraph): build-order steps 1 to 8

A working, offline-testable implementation of the Part 5 design: a supervisor routing six agents,
strict tool schemas, a deterministic booking workflow, a designer-review interrupt, an evaluation
set and a pilot plan. Run it:

    pip install -r requirements.txt
    python -m pytest -q          # tests (the Postgres ones run against a real database)
    python eval/run_eval.py      # 30-case evaluation set, writes eval/report.md
	

## What each build-order step maps to
| Step | Where | Tested in |
|---|---|---|
| 1. State, tool schemas, mocked supplier | `lawi/state.py`, `schemas.py`, `mock/supplier.py`, `mock/payments.py`, `security.py` | all tests |
| 2. Intake agent + CRM tools (Part 4 flow) | `lawi/intake.py`, `tools/crm.py` | `tests/test_intake.py` |
| 3. Research + knowledge base + rate sheet | `lawi/research.py`, `kb.py`, `ratesheet.py`, `data/dmc_rate_sheet_TEMPLATE.csv` | `tests/test_research_planner.py` |
| 4. Planner + validator (Part 2 templates) | `lawi/planner.py`, `validator.py` | `tests/test_research_planner.py` |
| 5. Pricing + margin rules + designer interrupt | `lawi/pricing.py`, `graph.py` (`make_human`) | `tests/test_pricing.py`, `tests/test_graph_e2e.py` |
| 6. Deterministic booking + payment sandbox | `lawi/booking.py`, `graph.py` (booking subgraph) | `tests/test_booking.py`, e2e |
| 7. Concierge + disruption monitoring | `lawi/concierge.py` | `tests/test_concierge.py`, e2e |
| 8. Evaluation set + closed pilot | `eval/`, `docs/PILOT_PLAN.md` | `tests/test_eval.py` |

## Design rules enforced in code (not prompts)
- The supervisor cannot route to booking unless: designer approved THIS quote, the traveler confirmed
  with a timestamp, the quote is valid and unexpired, and no blocking flag is open (`booking.check_gates`,
  checked again inside the booking subgraph).
- Money-moving steps are a fixed workflow with idempotency keys, signed-webhook verification and saga
  compensation (release holds, refund). No model output can create a payment.
- All prices come from `pricing.build_quote` (Decimal). Travelers never see net rates or margin.
- Card and passport numbers are redacted at ingestion, before any state or checkpoint sees them.
- Supplier text is scanned as untrusted data; injection attempts are dropped and flagged.
- Concierge may propose rebooking options, never execute them.

## What is real and what is a stub (be clear before relying on it)
**Real and tested:** state, schemas, routing rules, validator, pricing, booking workflow, redaction,
interrupts, the evaluation harness (verified to fail when the booking gates or PII redaction are disabled).

**Stubbed, for you to replace:**
- **Agent "brains" are deterministic policies. Claude (v9) only answers traveler questions** (see `docs/CLAUDE_LAYER.md`, off by default). Intake is a step machine with regex
  parsing; planner picks from fixed templates. To use Claude, replace a node with
  `create_react_agent(ChatAnthropic(...), tools, prompt=PART5_PROMPT)` and keep the same tools, the
  validator and the gates. Run `eval/run_eval.py` on every change.
- **Supplier data is a mock with placeholder names and prices.** Load a real DMC sheet with
  `ratesheet.load_rate_sheet` (the CSV in `data/` is a template with SAMPLE rows), then a real API/MCP adapter.
- **Knowledge base is sample text.** Replace with vetted partner notes and pgvector retrieval.
- **FX, thresholds, markup, child factor** in `lawi/config.py` are placeholders.
- **Payments** use a sandbox. Use your gateway's hosted, tokenized checkout and verify its signatures.
- **Checkpointer** is in-memory. Use `PostgresSaver` in production.
- Only Kenya templates exist (10-day A, 7-day family B, 3-day weekend C).

## Claude answer layer (v9)
Layered prompts (core v1.1 + persona + region + agent role), output guardrails, a global kill switch and the 55-case suite.
Off by default (`LAWI_LLM=off`). Read `docs/CLAUDE_LAYER.md`. Tests: `tests/test_llm_layer.py`, `tests/test_live_suite.py`.
Live run: `python -m eval.live_suite` (needs `ANTHROPIC_API_KEY`).

## Production persistence (PostgresSaver)
`lawi/persistence.py`, `lawi/booking_store.py`, `scripts/`, `sql/roles.sql`, `docker-compose.yml`,
`.env.example` and `docs/POSTGRES.md` add Postgres-backed checkpoints, a restart-safe booking store, an
encrypted traveler vault, privacy-preserving thread ids, schema setup and retention. Start with
`docs/POSTGRES.md`. Install extras with `pip install -r requirements-postgres.txt`.

## HTTP service and referral mode
`lawi/service/` is a FastAPI service that connects WhatsApp to the agents, with a **referral mode** (the default)
that matches the website's promise: Lawi plans, a designer approves, the traveler agrees to share their details,
and a licensed partner operator confirms prices and availability. No holds or payments in that mode.
Start with `docs/SERVICE.md`. Try it locally without Meta: `python scripts/run_dev.py --pg` and
`python scripts/simulate_whatsapp.py`.


## app-v8 additions
See `docs/APP_V8.md` (safety gate, five personas, FlightLogisticsAgent, Postgres knowledge base, consent-gated leads, handoffs with PDF quotes, the spec's REST endpoints). Env vars: `.env.example`.

## Deploying
Railway: `docs/RAILWAY.md`, `railway.toml`, `Dockerfile`, `requirements-prod.txt`.
