"""Railway pre-deploy step: migrate the schema, then load the knowledge-base workbook only when you switch it on.

    LAWI_KB_LOAD_ON_DEPLOY=1   load data/lawi_travel_knowledge_base.xlsx on this deploy (replaces the 9 KB tables)
    (unset or 0)               migrate only; the knowledge base is left exactly as it is
    LAWI_KB_XLSX=path          optional, another workbook path

Turn the variable on in Railway when the workbook changed, deploy, then turn it off again.
A workbook that fails its checks stops the deploy before the new version goes live. Leads and handoffs are never touched."""
import os, subprocess, sys
from pathlib import Path

here = Path(__file__).resolve().parent
py = sys.executable

def run(*args):
    r = subprocess.run([py, *map(str, args)])
    if r.returncode: sys.exit(r.returncode)

run(here / 'init_db.py')
if os.getenv('LAWI_KB_LOAD_ON_DEPLOY', '').strip().lower() in ('1', 'true', 'yes', 'on'):
    xlsx = os.getenv('LAWI_KB_XLSX') or str(here.parent / 'data' / 'lawi_travel_knowledge_base.xlsx')
    print(f'LAWI_KB_LOAD_ON_DEPLOY is on: loading {xlsx}')
    run(here / 'seed_kb_xlsx.py', xlsx)
else:
    print('Knowledge base not reloaded (LAWI_KB_LOAD_ON_DEPLOY is off).')
