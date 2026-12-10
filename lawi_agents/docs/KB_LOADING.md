# Loading the knowledge base (one workbook)

`data/lawi_travel_knowledge_base.xlsx` is the single source file. Nine tabs go to Postgres; four red tabs
(Partner Terms - Hotels, Partner Terms - Cars, Leads Register, Handoffs Log) and README / Open Items / Change Log are never read.

1. Migrate the schema (migrator role, safe to repeat; upgrades v1 tables in place): `railway run python scripts/init_db.py`
2. Check the file: `python scripts/seed_kb_xlsx.py data/lawi_travel_knowledge_base.xlsx --dry-run`
3. Load: `railway run python scripts/seed_kb_xlsx.py data/lawi_travel_knowledge_base.xlsx`
   (each tab present replaces its table, all in one transaction; `--only "FAQ,Visa & Entry"` loads some tabs)

Status: every row has `status` = verified | needs_review | needs_approval | retired. The bot quotes only the statuses in
`LAWI_KB_STATUSES` (default `verified`). To publish a row, check it against its source, fill `source_url` and `last_verified`,
set `status` to `verified`, and reload. A `verified` row without a source or date is refused. A source on lawitravel.com is refused.
Commissions, contacts and leads stay in the red tabs and are never loaded.

## Loading on deploy (switch)
`railway.toml` runs `scripts/predeploy.py` before each deploy: it always migrates the schema, and reloads the workbook only when
`LAWI_KB_LOAD_ON_DEPLOY=1`. When the workbook changes: replace `data/lawi_travel_knowledge_base.xlsx`, set the variable to 1 in Railway,
deploy, then set it back to 0. A workbook that fails its checks stops the deploy. Manual loading (steps above) still works.
