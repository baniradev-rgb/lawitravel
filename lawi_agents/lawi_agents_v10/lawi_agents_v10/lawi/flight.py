"""FlightLogisticsAgent: the silent specialist behind every persona (spec section 4).

  1. Transit-visa guidance for the hubs LHR, FRA, DXB, ADD. GUIDANCE ONLY: transit rules depend on the passport,
     the route and the ticket, and change often. We never give a final verdict. We point to the official source
     and flag the thread for a human.
  2. Safari bush-flight luggage rules (Safarilink, Airkenya, Coastal Aviation): soft bags, 15 kg per passenger.
     Figures come from the airlines table when present; the 15 kg house rule is the fallback. Always confirm
     with the airline.
  3. Tracked Travelpayouts / Aviasales search links (marker from TRAVELPAYOUTS_MARKER) with the FTC disclosure.
     Prices come only from the Travelpayouts Data API (cached search history, so indicative). Without a token
     or when the API fails, we still return a search link and say that no price is available. Never invented.
Check the current Travelpayouts docs before launch: endpoints and fields change."""
import re
from dataclasses import dataclass, field
from datetime import date

FTC_DISCLOSURE = '(affiliate link: LawiTravel may earn a commission at no extra cost to you)'
BUSH_FLIGHT_KG = 15.0
BUSH_CARRIERS = ('Safarilink', 'Airkenya', 'Coastal Aviation')

HUBS = {
    'LHR': dict(name='London Heathrow (UK)', url='https://www.gov.uk/check-uk-visa',
                rule='The UK requires a Direct Airside Transit Visa (DATV) from nationals of some countries even if you never leave '
                     'the airport. The list changes, so check it for your passport before you buy a ticket.'),
    'FRA': dict(name='Frankfurt (Germany)', url='https://www.auswaertiges-amt.de/en/visa-service',
                rule='Germany requires an airport transit visa from nationals of some countries, even for a connection inside the '
                     'international transit area. Check the current list for your passport before you buy.'),
    'DXB': dict(name='Dubai (UAE)', url='https://u.ae/en/information-and-services/visa-and-emirates-id',
                rule='Transit rules in the UAE depend on your passport, the length of the layover and whether you leave the airport. '
                     'Check the official guidance for your nationality.'),
    'ADD': dict(name='Addis Ababa (Ethiopia)', url='https://www.evisa.gov.et',
                rule='Ethiopia has its own transit and e-visa rules that depend on your passport and layover. Check the official '
                     'portal for your nationality.'),
}
HUB_ALIASES = {'LHR': ['london', 'heathrow', 'lhr'], 'FRA': ['frankfurt', 'fra'], 'DXB': ['dubai', 'dxb', 'emirates', 'flydubai'],
               'ADD': ['addis', 'add', 'ethiopian']}

AIRPORTS = {  # origin and destination codes we understand in free text (not a full database)
    'JFK': ['jfk', 'new york'], 'LHR': ['lhr', 'london', 'heathrow'], 'LGW': ['lgw', 'gatwick'], 'ATL': ['atl', 'atlanta'],
    'IAD': ['iad', 'washington'], 'ORD': ['ord', 'chicago'], 'YYZ': ['yyz', 'toronto'], 'LOS': ['los', 'lagos'],
    'ACC': ['acc', 'accra'], 'NBO': ['nbo', 'nairobi'], 'MBA': ['mba', 'mombasa'], 'JRO': ['jro', 'kilimanjaro'],
    'DAR': ['dar es salaam'], 'ZNZ': ['znz', 'zanzibar'], 'EBB': ['ebb', 'entebbe'], 'KGL': ['kgl', 'kigali'],
    'JNB': ['jnb', 'johannesburg'], 'CPT': ['cpt', 'cape town'], 'VFA': ['vfa', 'victoria falls'], 'MUB': ['mub', 'maun'],
    'WDH': ['wdh', 'windhoek'], 'LUN': ['lun', 'lusaka'], 'FRA': ['frankfurt'], 'DXB': ['dubai'], 'ADD': ['addis ababa', 'addis'],
    'DKR': ['dakar'], 'DSS': ['dss'],
}

FLIGHT_WORDS = re.compile(r'\b(flights?|fly(ing)?|airlines?|airfares?|layovers?|stop-?overs?|connecting|connection flight|transit|'
                          r'airport|baggage|luggage|bags?|duffel|bush flights?|ticket|tickets|boarding|datv|visa for transit)\b', re.I)
PRICE_WORDS = re.compile(r'\b(price|cost|how much|cheap(est)?|fare|fares|ticket|tickets)\b', re.I)
CODE_RE = re.compile(r'\b(' + '|'.join(AIRPORTS) + r')\b')


STRONG_WORDS = re.compile(r'\b(airlines?|airfares?|layovers?|stop-?overs?|baggage|luggage|duffel|datv|transit|bush flights?|'
                          r'safarilink|airkenya|coastal aviation|cheap(est)? flights?|flight (price|cost|time))\b', re.I)


def detect_flight_intent(text, strict=False):
    """strict=True is used while the traveler is answering intake questions: an answer such as 'we will fly into
    Nairobi' must not hijack the flow, so only a question mark or a strong flight word counts."""
    t = text or ''
    if strict: return bool(STRONG_WORDS.search(t) or ('?' in t and FLIGHT_WORDS.search(t)))
    if FLIGHT_WORDS.search(t): return True
    return bool(CODE_RE.search(t) and PRICE_WORDS.search(t))


def _airport_hits(text):
    t = (text or '').lower()
    hits = []   # (position, code)
    for code, names in AIRPORTS.items():
        pat = '|'.join(re.escape(n) for n in set(names + [code.lower()]))
        for m in re.finditer(r'\b(' + pat + r')\b', t):
            hits.append((m.start(), code))
    hits.sort()
    out = []
    for _, c in hits:
        if c not in out: out.append(c)
    return out


NATIONALITIES = ['american', 'british', 'canadian', 'australian', 'irish', 'german', 'french', 'indian', 'chinese', 'nigerian', 'ghanaian',
                 'kenyan', 'tanzanian', 'ugandan', 'rwandan', 'ethiopian', 'south african', 'zimbabwean', 'zambian', 'botswana',
                 'namibian', 'senegalese', 'egyptian', 'pakistani', 'bangladeshi', 'cameroonian', 'somali', 'congolese', 'sri lankan',
                 'filipino', 'brazilian', 'jamaican', 'haitian', 'iranian', 'iraqi', 'afghan', 'eritrean', 'sudanese', 'ivorian']


def detect_passport(text):
    """Passport nationality from phrases like 'I hold a Nigerian passport' or 'I'm Ghanaian'. Returns lower case or None."""
    t = (text or '').lower()
    for n in sorted(NATIONALITIES, key=len, reverse=True):
        if re.search(rf"\b{n}\s+(passport|citizen|national)|\b(i am|i'm|we are|we're|am)\s+(a\s+|an\s+)?{n}\b|passport\s*(is|:)?\s*{n}", t):
            return n
    return None


def parse_flight_query(text, today=None):
    """Pulls origin/destination/dates out of free text. Returns {} fields as None when unknown."""
    t = text or ''
    codes = _airport_hits(t)
    origin = dest = None
    m = re.search(r'\bfrom\s+([a-z .]+?)\s+to\s+([a-z .]+?)(?=\s+(on|in|for|around|by)\b|[,.?!]|$)', t, re.I)
    if m:
        a, b = _airport_hits(m.group(1)), _airport_hits(m.group(2))
        origin, dest = (a[0] if a else None), (b[0] if b else None)
    if not (origin and dest) and len(codes) >= 2:
        origin, dest = origin or codes[0], dest or codes[1]
    via = [h for h in HUBS if any(re.search(r'\b' + re.escape(a) + r'\b', t, re.I) for a in HUB_ALIASES[h])]
    via = [h for h in via if h not in (origin, dest)] if (origin or dest) else via
    dates = re.findall(r'\b(20\d\d-\d\d-\d\d)\b', t)
    return {'origin': origin, 'destination': dest, 'via_hubs': via, 'depart': dates[0] if dates else None,
            'return': dates[1] if len(dates) > 1 else None, 'bush_flight': bool(re.search(
                r'bush|safarilink|airkenya|air kenya|coastal aviation|small plane|light aircraft|duffel|soft bag|mara flight', t, re.I)),
            'asks_price': bool(PRICE_WORDS.search(t))}


def affiliate_url(origin, dest, depart=None, ret=None, marker='', pax=1, link=None):
    """Tracked Aviasales search link. `link` is the path the Data API returns (append it to aviasales.com);
    otherwise build the short search path: ORIGIN + DDMM + DEST [+ DDMM] + passengers."""
    if link:
        url = 'https://www.aviasales.com' + (link if link.startswith('/') else '/' + link)
    else:
        def ddmm(s): return s[8:10] + s[5:7]
        path = f"{origin}{ddmm(depart) if depart else ''}{dest}{ddmm(ret) if ret else ''}{pax}"
        url = f'https://www.aviasales.com/search/{path}'
    if not marker: return url
    return url + ('&' if '?' in url else '?') + 'marker=' + marker


class TravelpayoutsClient:
    """Data API client. Cached prices from search history: indicative only, not bookable fares."""
    BASE = 'https://api.travelpayouts.com/aviasales/v3/prices_for_dates'

    def __init__(self, token='', marker='', http=None, timeout=8.0):
        self.token, self.marker, self.timeout = token, marker, timeout
        self._http = http

    @property
    def live(self): return bool(self.token)

    def prices(self, origin, dest, depart=None, ret=None, currency='usd', limit=3, direct=False):
        if not self.token: return None
        import httpx
        params = {'origin': origin, 'destination': dest, 'cy': currency, 'limit': limit, 'sorting': 'price', 'unique': 'false',
                  'one_way': 'false' if ret else 'true', 'direct': 'true' if direct else 'false'}
        if depart: params['departure_at'] = depart
        if ret: params['return_at'] = ret
        try:
            cli = self._http or httpx
            r = cli.get(self.BASE, params=params, headers={'X-Access-Token': self.token}, timeout=self.timeout)
            if r.status_code != 200: return None
            body = r.json()
            if not body.get('success', True): return None
            return [{'price': d.get('price'), 'currency': (body.get('currency') or currency).upper(), 'airline': d.get('airline'),
                     'transfers': d.get('transfers'), 'departure_at': d.get('departure_at'), 'link': d.get('link')}
                    for d in (body.get('data') or [])[:limit] if d.get('price') is not None]
        except Exception:
            return None


@dataclass
class FlightResult:
    text: str
    query: dict
    affiliate_url: str = None
    flags: list = field(default_factory=list)
    needs_human_review: bool = False
    asks: list = field(default_factory=list)


class FlightLogisticsAgent:
    def __init__(self, client=None, airlines=None, watchlist=None, marker=''):
        """airlines: callable returning rows of the airlines table. watchlist: nationalities known to need
        transit visas at a hub (loaded from your verified data); it only raises the warning level."""
        self.client = client or TravelpayoutsClient(marker=marker)
        self.marker = marker or self.client.marker
        self.airlines = airlines or (lambda: [])
        self.watchlist = {h: {n.lower() for n in v} for h, v in (watchlist or {}).items()}

    # ---- pieces
    def datv_warnings(self, passport, hubs):
        out = []
        for h in hubs:
            info = HUBS[h]; level = 'check'
            if passport and passport.lower() in self.watchlist.get(h, set()): level = 'likely_required'
            if not passport:
                msg = f"Connecting via {info['name']}? {info['rule']} Tell me which passport you hold and I'll point you to the right page."
            elif level == 'likely_required':
                msg = (f"Heads up: with a {passport.title()} passport you may need a transit visa at {info['name']}. "
                       f"Please confirm on the official page before buying: {info['url']}")
            else:
                msg = f"{info['rule']} Official source: {info['url']}"
            out.append({'hub': h, 'level': level, 'message': msg, 'source': info['url']})
        return out

    def bush_rules(self):
        rows = [r for r in self.airlines() if any(c.lower() in (r.get('airline_name') or '').lower() for c in BUSH_CARRIERS)]
        lines = []
        for r in rows:
            kg = r.get('luggage_limit_kg')
            lines.append(f"{r['airline_name']}: {kg} kg" + (f". {r['luggage_policy']}" if r.get('luggage_policy') else ''))
        base = (f"Safari bush flights ({', '.join(BUSH_CARRIERS)}) usually limit luggage to about {BUSH_FLIGHT_KG:.0f} kg "
                f"({BUSH_FLIGHT_KG * 2.2046:.0f} lb) per person in a soft-sided duffel, because bags go into small cargo pods. "
                "Hard suitcases are usually not accepted. Please confirm the current limit with the airline or your operator.")
        return base + (' From our records: ' + ' | '.join(lines) if lines else '')

    def respond(self, text, passport=None, today=None):
        q = parse_flight_query(text, today)
        parts, flags, asks, human = [], [], [], False
        for w in self.datv_warnings(passport, q['via_hubs']):
            parts.append(w['message']); human = True
            if 'transit_visa_check' not in flags: flags.append('transit_visa_check')
        if q['bush_flight'] or re.search(r'\b(luggage|baggage|bags?|weight|kg)\b', text or '', re.I):
            parts.append(self.bush_rules())
        url = None
        if q['origin'] and q['destination']:
            prices = self.client.prices(q['origin'], q['destination'], q['depart'], q['return'])
            best = prices[0] if prices else None
            url = affiliate_url(q['origin'], q['destination'], q['depart'], q['return'], self.marker, link=best and best.get('link'))
            if best:
                parts.append(f"The lowest fare we found for {q['origin']} to {q['destination']} is around {best['price']:,.0f} {best['currency']}"
                             " (from cached searches, so indicative only; the price can change before you book).")
            else:
                parts.append(f"I can't show a live fare for {q['origin']} to {q['destination']} right now, but this search shows current options.")
            parts.append(f"Compare flights here: {url} {FTC_DISCLOSURE}")
            if not q['depart']: asks.append('dates')
        elif q['asks_price'] or detect_flight_intent(text) and not q['via_hubs'] and not q['bush_flight']:
            asks.append('route')
            parts.append("Happy to help with flights. Which city are you flying from and to, and on what dates?")
        if human: parts.append("A designer will double-check the transit rules with you; this is guidance, not a visa decision.")
        return FlightResult(text='\n\n'.join(parts), query=q, affiliate_url=url, flags=flags, needs_human_review=human, asks=asks)
