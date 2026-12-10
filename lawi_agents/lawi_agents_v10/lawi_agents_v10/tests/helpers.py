from lawi.mock.supplier import SupplierMock
from lawi.kb import KnowledgeBase

def brief_a(**kw):
    b = dict(consent=True, interests=['big cats', 'migration'], start_date='2026-07-10', end_date='2026-07-20',
             adults=2, children_ages=[], budget_pp=9000, currency='USD', style='tented camps',
             passports=['US'], residence='US', contact_name='Sam Carter')
    b.update(kw); return b

def brief_b(**kw):
    b = dict(consent=True, interests=['safari', 'culture'], start_date='2026-12-18', end_date='2027-01-02',
             adults=3, children_ages=[8, 11], elders=True, budget_pp=4000, currency='USD',
             passports=['US', 'KE'], residence='US', citizenship_in_destination=None, contact_name='Nia Fan')
    b.update(kw); return b

def brief_c(**kw):
    b = dict(consent=True, interests=['bush'], start_date='2026-07-03', end_date='2026-07-05', adults=2,
             children_ages=[], budget_pp=60000, currency='KES', passports=['KE'], residence='KE',
             contact_name='Lerato Fan')
    b.update(kw); return b

def deps():
    return SupplierMock(), KnowledgeBase()
