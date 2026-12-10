# PostgresSaver for Lawi Travel: setup and operations

Why: a traveler may take days to answer the designer's quote, return the secure form, or pay. The graph
must pause at those points and resume correctly after a deploy or crash. `PostgresSaver` stores the graph
state; `lawi/booking_store.py` stores what must also be restart-safe for money-moving steps.

## Quick start (local)

    docker compose up -d                                   # Postgres 16
    python scripts/gen_keys.py                             # copy the 3 keys into .env (see .env.example)
    export LAWI_DATABASE_URL=postgresql://lawi:lawi_dev_password@localhost:5432/lawi
    pip install -r requirements-postgres.txt
    python scripts/init_db.py                              # create/migrate tables (run once per deploy)
    python scripts/demo_restart.py                         # journey with a "restart" at every pause

No Docker? `python scripts/demo_restart.py --embedded` starts a throwaway Postgres (needs `pgserver`).
Tests: `python -m pytest -q` (uses an embedded Postgres, or set `LAWI_TEST_DATABASE_URL`).

## What is stored where

| Data | Table(s) | Protection |
|---|---|---|
| Graph state, history, pending interrupts | `checkpoints`, `checkpoint_blobs`, `checkpoint_writes` | AES encryption of every value when `LAWI_CHECKPOINT_AES_KEY` is set |
| Booking records and idempotency keys | `lawi_bookings` | Plain JSON: contains no traveler documents. Financial record: never purged by the scripts |
| Traveler documents (names, passport details) | `lawi_vault` | AES-GCM ciphertext, separate key `LAWI_VAULT_KEY`, ref bound as associated data |
| Thread ids | `thread_id` columns | HMAC of the phone number (`thread_id_for`), so no raw numbers in keys |

**Rule: traveler documents never travel through the graph.** The secure form endpoint writes them to the
vault and resumes the graph with `{'vault_ref': ref}`. A resume payload is persisted by the checkpointer
(a test proves it lands in `checkpoint_writes` in plaintext if encryption is off). Inline payloads still work
for development, are flagged in the booking events, and are covered by checkpoint encryption.

## Wiring it into a server

The tested service is `lawi/service/` (see `docs/SERVICE.md`). The sketch below predates it and is kept for reference only.

### Original sketch (not tested)

    from contextlib import asynccontextmanager
    from fastapi import FastAPI
    from lawi.persistence import PgSettings, open_runtime, make_app, thread_id_for

    @asynccontextmanager
    async def lifespan(app):
        with open_runtime(PgSettings.from_env()) as rt:      # ONE pool + saver per process
            app.state.rt = rt
            yield

    # WhatsApp message: app = make_app(rt, thread_id_for(phone, case, settings.thread_pepper), supplier, payments)
    #                   app.say(text, market=..., phone=phone)
    # Designer decision: app.resume({'designer_approved': True/False, 'notes': ...})
    # Secure form post: ref = rt.vault.put(form_data); app.resume({'vault_ref': ref})
    # Payment webhook : app.resume({'payload': raw_body, 'signature': header})   # signature is verified in code

`LawiApp` is synchronous, so run it in a worker thread pool (or use `AsyncPostgresSaver` and an async
variant if you move to an async server). Serialise requests per thread id (a queue per traveler) so two
messages for one conversation never run at the same time.

## Production checklist

- **TLS:** `sslmode=require` (or `verify-full`). `PgSettings.validate()` rejects production URLs without it.
- **Two roles:** `sql/roles.sql`. `lawi_migrator` runs `init_db.py`; the app runs as `lawi_app` with data
  access only (tested: it can run conversations but cannot create or drop tables).
- **Keys:** `LAWI_CHECKPOINT_AES_KEY`, `LAWI_VAULT_KEY`, `LAWI_THREAD_PEPPER` in a secrets manager, backed up
  separately from database backups. Losing a key makes that data unreadable. **Key rotation is not implemented.**
- **Migrations at deploy only** (`init_db.py`), never per request. It takes an advisory lock, so parallel
  deploys are safe. It polls `pg_try_advisory_lock` on purpose: a blocking lock deadlocks against LangGraph's
  `CREATE INDEX CONCURRENTLY` (found in testing).
- **Pool sizing:** `LAWI_PG_POOL_MAX` must exceed concurrent requests plus concurrent bookings, because each
  in-flight booking holds one connection for its advisory lock.
- **PgBouncer:** the pool already uses `prepare_threshold=0`. Session-level advisory locks (migration lock,
  booking lock) do not work in transaction-pooling mode: connect the app directly or use session pooling.
  Verify this in your environment.
- **Backups:** regular `pg_dump` or point-in-time recovery. Test a restore, including decrypting a checkpoint.
- **Retention:** schedule `scripts/purge_threads.py` (dry run first). It deletes idle threads, keeps threads
  with a confirmed booking unless told otherwise, can shrink history with `--prune-confirmed`, and can purge
  old vault entries with `--vault-days`. Decide periods with your lawyer; tax and accounting rules differ by
  country and may require keeping booking records longer than conversations.
- **Monitoring:** pool wait times, table sizes (`checkpoint_writes` grows fastest), count of threads waiting
  on interrupts, bookings stuck in `awaiting_payment`, failed webhooks (`webhook_rejected_bad_signature`).

## What the tests prove (tests/test_persistence.py, real Postgres)

Restart at every pause point still completes a booking; threads are isolated; idempotent start survives a
restart; four simultaneous webhooks confirm exactly once (the lock is verified by disabling it and watching
the test fail); vault refs keep passport data out of every checkpoint table; checkpoints are unreadable
without the key and with a wrong key; vault ciphertexts cannot be swapped between refs; retention dry-run,
apply and keep-confirmed behaviour; pruning keeps the conversation working; the app role cannot change the
schema; scripts behave (including bad configuration and dry-run default).

## Not covered

External systems are still mocks (supplier, payments): after a restart they are assumed to hold their own
state, as real APIs do. No key rotation, no multi-region or failover testing, no load test, and no async
saver variant. The FastAPI snippet above is a sketch.
