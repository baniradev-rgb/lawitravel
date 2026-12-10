"""RETIRED. Use scripts/seed_kb_xlsx.py instead.

    python scripts/seed_kb_xlsx.py lawi_travel_knowledge_base.xlsx --dry-run
    python scripts/seed_kb_xlsx.py lawi_travel_knowledge_base.xlsx

The old script was removed because it:
  - carried its own copy of the table definitions, which drifted from sql/kb_schema.sql;
  - ran TRUNCATE ... CASCADE and reloaded Leads Register and Handoffs Log from the workbook, which wipes real leads and handoffs;
  - used DATABASE_URL, usually with a superuser, instead of the service's LAWI_DATABASE_URL.
The new loader never touches leads, handoffs or commercial (partner/commission/contact) data, and checks every column against the schema first."""
import sys
sys.exit(__doc__)
