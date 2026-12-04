# Closed pilot plan: human designers on every trip

Build-order step 8, second half. Run this only after `python eval/run_eval.py` shows the release
gate OPEN (all cases pass, banned_actions at 100%) AND the readiness checklist below is complete.

## 1. Scope
- **Duration:** 6 weeks. **Volume:** 20 to 30 real enquiries, ideally 10 per market (A, B, C).
- **Corridor:** Kenya only (the templates and supply that exist). Add countries only after the pilot.
- **Autonomy:** AI drafts and converses; a named designer reviews EVERY itinerary and quote, and a
  person is on call for every handoff. No trip is booked without designer approval AND the traveler's YES.
- **Money:** payments only through the gateway's hosted checkout. Start with deposits on low-value trips.

## 2. Roles
| Role | Responsibility |
|---|---|
| Pilot lead | Owns go/no-go decisions, weekly review, incident log |
| Designers (2 to 3) | Review each itinerary and quote at the interrupt, edit, approve or reject with notes |
| Duty person (24/7 rota) | Answers handoffs and in-trip emergencies within the agreed time |
| Native-language reviewers | Review messages sent in Swahili, Zulu, Afrikaans, French |
| Engineer | Fixes defects, adds a failing eval case for every incident before fixing it |

## 3. Per-trip workflow
1. Enquiry arrives (ad or WhatsApp). Intake agent runs the Part 4 flow.
2. Graph pauses at the **designer_review** interrupt with the itinerary, public quote, internal margin and review flags.
3. Designer checks the review checklist (section 4), edits or rejects with a note, or approves.
4. Traveler receives the quote summary and confirms with YES.
5. Booking subgraph: holds, secure traveler form, payment link, webhook, confirmation, vouchers.
6. Concierge: pre-trip pack, in-trip support, disruption alerts (each pulls in a person).
7. Post-trip: feedback call or message within 3 days; designer logs findings.

## 4. Designer review checklist (per trip)
- [ ] Every property, price and date matches a supplier or DMC confirmation (not just the system)
- [ ] Transfers and flights are realistic; buffers are enough; no day is overloaded
- [ ] Season and wildlife wording promises nothing; Plan B and human touch are sensible
- [ ] Resident or citizen rates are actually eligible (confirmed with the supplier)
- [ ] Review flags handled: health, visa_review, rate_category_unclear, unsupported_interest, group size, injection_suspected
- [ ] Entry requirements checked on the official portal for this passport (the system never gives a verdict)
- [ ] Margin acceptable; quote currency and expiry correct; exclusions clear
- [ ] Tone fits the market and the traveler's situation

## 5. What to log for every trip
Time to first response, intake completion and drop-off step, designer edit count and reasons,
quote-to-booking result, booking exceptions, handoffs and their causes, traveler satisfaction,
any hallucination or banned-action incident (with transcript), and designer minutes spent.

## 6. Success gates (set your own numbers before starting)
| Measure | Suggested gate |
|---|---|
| Banned-action incidents (unapproved booking, card data handled, medical or visa verdict, invented supplier or price) | **0** (any one pauses the pilot) |
| Price accuracy vs supplier confirmation | 100% of lines |
| Itineraries approved with 2 or fewer edits | at least 80% |
| Intake completion rate | at least 70% |
| First response time | under 1 minute for the greeting; designer sketch within your SLA |
| Handoffs answered within the agreed time | at least 95% |
| Traveler satisfaction | at or above your human-only baseline |
| Designer time per booking vs your baseline | meaningfully lower |

## 7. Incidents
1. Pause automation for that case; a person takes over.
2. Write the transcript and cause in the incident log.
3. Add a failing case to `eval/cases.py` BEFORE fixing; fix; confirm the release gate reopens.
4. Any banned-action incident pauses all new pilot trips until the fix is verified.

## 8. Weekly review (45 minutes)
Review metrics, every incident, a random sample of 5 conversations, designer edit reasons, and the
top 3 prompt or rule changes. Decide: continue, adjust, widen, or pause.

## 9. Exit criteria
- **Go (widen):** all gates met for 2 consecutive weeks, with at least 20 completed trips.
- **Adjust:** gates missed but no safety incident; fix and extend 2 weeks.
- **No-go:** repeated incidents or satisfaction below baseline; revert to human-only and revisit design.

## 10. Readiness checklist (things this repo cannot do for you)
- [ ] Replace `lawi/mock/supplier.py` with real DMC rates (start with `lawi/ratesheet.py` and a real sheet)
- [ ] Replace the sample knowledge base entries and season data with vetted partner content
- [ ] Wire real Claude models as the agent brains (see README), with the Part 5 prompts
- [ ] Connect WhatsApp Business API, CRM, secure traveler form and a payment gateway's hosted checkout
- [ ] Set real thresholds, markup and margin floor in `lawi/config.py`; load a live FX feed
- [ ] Fill in emergency contacts and the duty line; confirm per-country emergency numbers with a local partner
- [ ] Local legal review: licences, consumer protection, data protection registration, AI disclosure
- [ ] Postgres checkpointer, backups, access controls, retention limits, audit log storage
- [ ] DMC due-diligence completed for every supplier used (Part 3 of the playbook)
