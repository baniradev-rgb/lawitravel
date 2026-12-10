"""Step 5: pricing tools and margin rules."""
from datetime import date
from lawi.pricing import build_quote, check_margin, quote_is_valid, public_view
from lawi.research import run_research
from lawi.planner import plan
from .helpers import brief_a, brief_b, brief_c, deps

def quote_for(brief, market, currency='USD', today=None, sup=None):
    sup, kb = (sup, deps()[1]) if sup else deps()
    r = run_research(brief, market, sup, kb); it = plan(brief, market, r, sup, kb)['selected']
    return build_quote(it, brief, market, currency, '2026-12-02', sup, r, today), sup, it, r

def test_market_a_quote_is_valid_with_healthy_margin():
    q, *_ = quote_for(brief_a(), 'A')
    assert q['status'] == 'valid' and q['pax'] == 2
    assert check_margin(q)['ok'] and q['internal']['margin'] >= 0.18
    assert abs(sum(l['amount'] for l in q['lines']) - q['total']) < 0.01    # lines add up to the total
    assert q['payment_schedule'][0]['label'] == 'Deposit'
    assert abs(sum(p['amount'] for p in q['payment_schedule']) - q['total']) < 0.02

def test_public_view_hides_net_rates_margin_and_supplier_refs():
    q, *_ = quote_for(brief_a(), 'A'); v = public_view(q)
    assert 'internal' not in v and 'margin' not in str(v) and 'supplier_refs' not in str(v)

def test_citizen_and_resident_pricing_is_lower():
    nr, *_ = quote_for(brief_b(), 'B')
    cit, *_ = quote_for(brief_b(citizenship_in_destination=True), 'B')
    assert cit['total'] < nr['total'] and cit['rate_category'] == 'citizen'
    assert 'rate_category_unclear' in nr['internal']['flags']

def test_children_pay_the_child_factor():
    two, *_ = quote_for(brief_a(), 'A')
    kids, *_ = quote_for(brief_a(children_ages=[10, 10]), 'A')
    assert kids['pax'] == 4 and two['total'] < kids['total'] < two['total'] * 2

def test_over_budget_needs_review():
    q, *_ = quote_for(brief_a(budget_pp=3000), 'A')
    assert q['status'] == 'needs_review' and 'over_budget' in q['internal']['reasons']

def test_margin_floor_is_enforced(monkeypatch):
    from lawi import config
    monkeypatch.setitem(config.MARKUP, 'A', 0.10)           # 9% margin, below the 18% floor
    q, *_ = quote_for(brief_a(), 'A')
    assert q['status'] == 'needs_review' and 'margin_below_floor' in q['internal']['reasons']

def test_expiry_is_ttl_or_earliest_rate_validity():
    q, *_ = quote_for(brief_a(), 'A', today=date(2026, 12, 2))
    assert q['expires_at'] == '2026-12-09'
    q2, *_ = quote_for(brief_a(), 'A', today=date(2027, 3, 28))      # MARA-C2 valid to 2027-03-31
    assert q2['expires_at'] == '2027-03-31'
    assert quote_is_valid(q2, date(2027, 3, 31)) and not quote_is_valid(q2, date(2027, 4, 1))

def test_local_currency_quote_uses_fx_and_instalments_for_market_c():
    qk, *_ = quote_for(brief_c(), 'C', currency='KES')
    qu, *_ = quote_for(brief_c(), 'C', currency='USD')
    assert abs(qk['total'] / qu['total'] - 129.0) < 0.5
    assert [p['label'] for p in qk['payment_schedule']][1:] == ['Instalment 1', 'Instalment 2', 'Instalment 3']

def test_price_change_after_research_is_flagged():
    sup, kb = deps(); b = brief_a(); r = run_research(b, 'A', sup, kb); it = plan(b, 'A', r, sup, kb)['selected']
    sup.stays['MARA-C2']['rates']['non_resident'] += 40                  # supplier changes price after research
    q = build_quote(it, b, 'A', 'USD', '2026-12-02', sup, r)
    assert 'price_changed:MARA-C2' in q['internal']['flags']

def test_group_and_high_value_flags():
    q, *_ = quote_for(brief_a(adults=12, budget_pp=20000), 'A')
    assert 'group_over_threshold' in q['internal']['flags']
