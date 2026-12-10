"""The knowledge-base workbook, the schema and the loader must stay in step."""
import copy, sys
from pathlib import Path
import pytest
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
import seed_kb_xlsx as L
from lawi.db_helpers import KB_TABLES, MemoryDb

XLSX = ROOT / 'data' / 'lawi_travel_knowledge_base.xlsx'
pytestmark = pytest.mark.skipif(not XLSX.exists(), reason='workbook not in repo')

@pytest.fixture(scope='module')
def loaded():
    return L.read_workbook(XLSX)

def test_workbook_passes_every_check(loaded):
    data, _ = loaded
    errors, _ = L.check(copy.deepcopy(data), L.schema_columns())
    assert errors == [] and set(data) == set(L.SHEETS.values()) == set(KB_TABLES)

def test_private_tabs_are_never_read(loaded):
    data, notes = loaded
    assert not {'leads_register', 'handoffs_log'} & set(data)
    assert sum('private sheet' in n for n in notes) == 4
    rows = L.db_rows(copy.deepcopy(data), L.schema_columns())
    assert not any(set(r) & L.NEVER_LOAD for rs in rows.values() for r in rs)

def test_bad_rows_are_refused(loaded):
    data = copy.deepcopy(loaded[0]); cols = L.schema_columns()
    data['faq'][0].update(status='verified', source_url=None)
    data['faq'][1]['status'] = 'maybe'
    data['airlines'][0]['mystery_column'] = 1
    data['faq'][2]['id'] = data['faq'][3]['id']
    errs = ' | '.join(L.check(data, cols)[0])
    for w in ('need a source_url', 'not one of', 'mystery_column', 'duplicate id'): assert w in errs

def test_status_filter_in_memory_db():
    db = MemoryDb(); db.kb_insert('faq', dict(id='a', question='q', status='verified')); db.kb_insert('faq', dict(id='b', question='q', status='needs_review'))
    assert [r['id'] for r in db.kb_list('faq')] == ['a']
    db2 = MemoryDb(statuses=('verified', 'needs_review')); db2.kb_insert('faq', dict(id='b', question='q', status='needs_review'))
    assert len(db2.kb_list('faq')) == 1
