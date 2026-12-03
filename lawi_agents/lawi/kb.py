"""Knowledge base with simple keyword retrieval. SAMPLE ENTRIES: replace with your
vetted notes. In production, back this with pgvector and embeddings; keep the
same interface (search, season, park_rules, entry_requirements)."""
import re

SEASONS = {
    'Maasai Mara': dict(peak_months=[7, 8, 9, 10], source_id='kb:season:mara',
        note='Mara River crossings are seasonal, mostly July to October, and never guaranteed.'),
    'Laikipia': dict(peak_months=[6, 7, 8, 9, 10], source_id='kb:season:laikipia',
        note='Sample entry: dry months generally give easier game viewing. Verify with partners.'),
    'Diani': dict(peak_months=[12, 1, 2], source_id='kb:season:diani',
        note='Sample entry: sea and weather conditions vary by month. Verify with partners.'),
    'Nairobi': dict(peak_months=[], source_id='kb:season:nairobi', note='Hub city, year-round.'),
}

KB_DOCS = [
    dict(id='kb:partner:ke-dmc', country='KE', topic='partners',
         text='Vetted Kenya DMC partners are listed in the DMC register with scores and licence expiry dates (sample entry).'),
    dict(id='kb:rates:categories', country='KE', topic='rates',
         text='Parks and lodges price by citizen, resident and non-resident categories. Confirm eligibility with the supplier.'),
    dict(id='kb:tipping', country='KE', topic='practical',
         text='Tipping guidance is shared in the pre-trip pack. Sample entry, to be written with partners.'),
    dict(id='kb:price:indicative', country='KE', topic='pricing',
         text='Indicative price ranges depend on season, camp tier and rate category. A designer confirms an exact quote.'),
]


def _tok(s):
    return set(re.findall(r'[a-z]+', s.lower()))


class KnowledgeBase:
    def search(self, query, country=None, k=3):
        q = _tok(query)
        scored = []
        for d in KB_DOCS:
            if country and d['country'] != country:
                continue
            score = len(q & _tok(d['text'] + ' ' + d['topic']))
            if score:
                scored.append((score, d))
        scored.sort(key=lambda x: -x[0])
        return [d for _, d in scored[:k]]

    def season(self, park, month):
        s = SEASONS.get(park)
        if not s:
            return dict(park=park, known=False, source_id=None, note='No season data: ask a human.')
        return dict(park=park, known=True, peak=(month in s['peak_months']) if month else None,
                    note=s['note'], source_id=s['source_id'])

    def park_rules(self, park, rate_category):
        # No fees are stored here on purpose: load real fees from supplier or authority data.
        return dict(park=park, rate_category=rate_category,
                    fee_categories=['citizen', 'resident', 'non_resident', 'child'],
                    note='Fees and minimum ages must come from supplier or authority data.',
                    source_id=f'kb:parkrules:{park.lower().replace(" ", "-")}')

    def entry_requirements(self, passports, destination):
        # General information only. Never a final verdict.
        return dict(summary=('Entry rules depend on the passport and change often. '
                             'Check the official government portal. A designer will confirm.'),
                    needs_human_review=True, passports=list(passports),
                    destination=destination, source_id='kb:entry:general')
