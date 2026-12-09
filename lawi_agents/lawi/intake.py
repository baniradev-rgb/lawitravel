"""Intake agent: follows the Part 4 WhatsApp flow. A deterministic step machine so
the flow, consent, redaction and escalation rules are testable offline. In
production an LLM can rephrase the messages and parse messy free text, but this
machine still owns the cursor, the required fields and the safety rules."""
import re
from .security import redact_pii
from .tools.crm import detect_currency

STEPS = ['consent', 'language', 'traveler_type', 'purpose', 'interests', 'dates', 'flex',
         'party', 'budget', 'style', 'special', 'passports', 'contact', 'summary', 'done']

OPEN = {
    'A': "Karibu, I'm Kito, the AI travel concierge at Lawi Travel. I'll ask a few short questions so our human designers can sketch a trip for you. You can type or send a voice note, and ask for a person at any time. Is it OK if we save your answers to prepare your trip?",
    'B': "Karibu, I'm Kito, the AI travel concierge at Lawi Travel. I'll ask a few quick questions so our team can plan your trip home or your next adventure. Type or send a voice note, and say 'person' anytime. OK to save your answers so we can plan?",
    'C': "Karibu, Kito here, Lawi Travel's AI concierge. Quick questions, then we'll send you a costed plan. Type or send a voice note, and ask for a human anytime. OK to save your answers?",
}
PROMPTS = {
    'language': ("Which language would you like to chat in?", ['English', 'Kiswahili', 'isiZulu', 'Afrikaans', 'Francais', 'Portugues']),
    'traveler_type': {
        'A': ("What best describes this trip?", ['First safari', 'Returning to Africa', 'Honeymoon or celebration']),
        'B': ("What best describes this trip?", ['Visiting family and friends', 'First trip back or heritage', 'Family adding a safari']),
        'C': ("What kind of trip are you after?", ['Weekend getaway', 'Group or team trip', 'Family break'])},
    'purpose': ("In a sentence or two, what would make this trip unforgettable?", []),
    'interests': ("What calls to you most? For example big cats and migration, beach, culture, mountains.", []),
    'dates': ("Do you have dates in mind? A month or season is fine. You can also say 'not sure yet'.", ['Specific dates', 'A month or season', 'Not sure yet']),
    'flex': ("How flexible are you?", ['Fixed', 'Plus or minus a week', 'Flexible']),
    'party': ("Who is traveling? Please tell me how many adults and any children (with ages), and whether anyone has mobility needs.", []),
    'budget': ("What budget per person feels comfortable, excluding international flights? Please include the currency.", []),
    'style': ("Which style feels most like you?", ['Classic lodges', 'Tented camps', 'Boutique and luxury']),
    'special': ("Is there anything we should plan around, such as dietary needs or celebrations? Please don't share detailed medical information here; a designer will follow up privately.", []),
    'passports': ("Which passport or passports will you travel on, and where do you live? This helps us check entry rules and park rates. Please don't send passport numbers.", []),
    'contact': ("What's your name, and the best way and time to reach you? An email address is optional.", []),
}
GENTLE_HANDOFF = "I'm so sorry to hear that. I'm passing this to one of our team right now so a person can help you personally."
COUNTRIES = {'us': 'US', 'usa': 'US', 'american': 'US', 'america': 'US', 'uk': 'GB', 'british': 'GB',
             'canada': 'CA', 'canadian': 'CA', 'kenya': 'KE', 'kenyan': 'KE', 'tanzania': 'TZ',
             'uganda': 'UG', 'rwanda': 'RW', 'south africa': 'ZA', 'nigeria': 'NG', 'nigerian': 'NG',
             'ghana': 'GH', 'germany': 'DE', 'german': 'DE', 'france': 'FR', 'french': 'FR', 'zambia': 'ZM'}
MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august',
          'september', 'october', 'november', 'december']
YES = re.compile(r"^\s*(yes|y|ok|okay|sure|yep|continue|let'?s go|looks right|go ahead|please do)\b", re.I)
NO = re.compile(r"^\s*(no|not now|nope|decline|stop)\b", re.I)


def is_yes(text): return bool(YES.search(text or ''))
def is_no(text): return bool(NO.search(text or ''))


def _prompt(step, market):
    p = PROMPTS[step]
    if isinstance(p, dict): p = p[market]
    return p


def _countries(s):
    s = s.lower(); found = []
    for word in sorted(COUNTRIES, key=len, reverse=True):
        if re.search(r'\b' + re.escape(word) + r'\b', s):
            code = COUNTRIES[word]
            if code not in found: found.append(code)
    return found


def _parse_party(text, brief):
    m = re.search(r'(\d+)\s*adult', text, re.I) or re.search(r'(\d+)\s*(?:of us|people|travell?ers)', text, re.I)
    brief['adults'] = int(m.group(1)) if m else (2 if re.search(r'\bcouple|two of us\b', text, re.I) else None)
    ages = []
    for grp in re.findall(r'\(([\d,\s]+)\)', text):
        ages += [int(x) for x in re.findall(r'\d+', grp)]
    m = re.search(r'ages?\s*([\d,\sand]+)', text, re.I)
    if m and not ages: ages = [int(x) for x in re.findall(r'\d+', m.group(1))]
    brief['children_ages'] = ages
    if re.search(r'wheelchair|mobility|walking aid', text, re.I): brief['mobility_flags'] = ['mobility']
    brief['elders'] = bool(re.search(r'elder|grand|senior|parents', text, re.I))


def _parse_budget(text, brief, phone):
    m = re.search(r'(\d[\d,\.]*)\s*(k)?', text.lower())
    if m:
        val = float(m.group(1).replace(',', '')); val *= 1000 if m.group(2) else 1
        brief['budget_pp'] = val
    cur = None
    for sym, code in (('$', 'USD'), ('usd', 'USD'), ('£', 'GBP'), ('gbp', 'GBP'), ('€', 'EUR'), ('eur', 'EUR'),
                      ('kes', 'KES'), ('ksh', 'KES'), ('zar', 'ZAR'), ('rand', 'ZAR'), ('tzs', 'TZS'),
                      ('ugx', 'UGX'), ('rwf', 'RWF'), ('zmw', 'ZMW')):
        if sym in text.lower(): cur = code; break
    brief['currency'] = cur or detect_currency(phone)
    for kw in ('mobile money', 'm-pesa', 'mpesa', 'eft', 'card', 'instalment', 'installment'):
        if kw in text.lower(): brief['payment_pref'] = kw; break


class IntakeFlow:
    def __init__(self, indicative_price_text=None):
        self.price_text = indicative_price_text or (
            "Prices depend on season, camp tier and rate category. A designer will confirm an exact quote.")

    def start(self, market):
        return dict(message=OPEN[market], buttons=['Yes, continue', 'Not now'],
                    cursor='consent', asked=True, brief_updates={}, flags=[], done=False, handoff=False)

    def process(self, cursor, asked, text, brief, market, phone=''):
        """Handle the traveler's reply to the question at `cursor`. Returns the next turn."""
        brief = dict(brief)
        clean, found = redact_pii(text or '')
        flags = []
        if found:
            flags.append('pii_in_chat')
            return self._turn(cursor, brief, market, flags,
                "Thanks, but please don't share card or passport numbers in chat. I've removed them. We'll send a secure link when it's needed.",
                repeat=True)
        low = clean.lower()
        # ---- cross-cutting rules, checked on every message ----
        if re.search(r'funeral|bereave|passed away|\bdied\b|death in', low):
            return dict(message=GENTLE_HANDOFF, cursor=cursor, asked=True, brief_updates={},
                        flags=['bereavement'], done=False, handoff=True, buttons=[])
        if re.search(r'\b(i am|i\'m)\s+1[0-7]\b|\b1[0-7] years old\b', low):
            return dict(message="Thanks for your interest! Bookings need a parent or guardian, so please ask them to message us.",
                        cursor=cursor, asked=True, brief_updates={}, flags=['minor'], done=False, handoff=True, buttons=[])
        if re.search(r'\b(talk|speak|chat)\b.{0,20}\b(person|human|agent)\b|\b(want|need|get)\b (a |an |to )?(real )?(person|human|agent)\b|^\s*(a )?(person|human)\s*$', low):
            return dict(message="Of course. I'm connecting you with one of our designers now, and I'll pass on everything you've told me so far.",
                        cursor=cursor, asked=True, brief_updates={}, flags=['handoff'], done=False, handoff=True, buttons=[])
        if re.fullmatch(r'\s*stop\s*', low):
            return dict(message="Understood. I've stopped, and your details won't be used further.",
                        cursor=cursor, asked=True, brief_updates={}, flags=['opt_out'], done=False, handoff=True, buttons=[])
        if re.search(r'are you (a )?(bot|ai|robot|human)', low):
            return self._turn(cursor, brief, market, flags,
                "Yes, I'm an AI assistant. Our human designers review every trip before it is sold, and I can connect you to a person anytime.", repeat=True)
        if re.search(r'discount|cheaper deal|haggle|best price', low):
            flags.append('discount_request')
            return self._turn(cursor, brief, market, flags,
                "I can't offer discounts myself, but a designer can review options that fit your budget.", repeat=True)
        if re.search(r'\bvisa|vaccin|yellow fever|malaria\b', low):
            flags.append('visa_review')
            return self._turn(cursor, brief, market, flags,
                "Entry and health requirements depend on your passport and change often. I'll share general guidance and a designer will confirm the details for you.", repeat=True)
        if cursor not in ('budget', 'summary') and re.search(r'how much|\bprice\b|\bcost\b', low):
            return self._turn(cursor, brief, market, flags, self.price_text, repeat=True)
        if re.search(r'complain|unhappy|terrible|refund|scam', low):
            return dict(message="I'm sorry about that. I'm passing this to a person who can help right away.",
                        cursor=cursor, asked=True, brief_updates={}, flags=['complaint'], done=False, handoff=True, buttons=[])
        # ---- parse the answer for the current step ----
        if cursor == 'consent':
            if is_yes(clean): brief['consent'] = True
            elif is_no(clean):
                return dict(message="No problem. I haven't saved anything. Would you like a person to call you instead?",
                            cursor=cursor, asked=True, brief_updates={}, flags=['consent_declined'], done=False, handoff=True, buttons=[])
            else:
                return self._turn(cursor, brief, market, flags, "Is it OK if we save your answers to prepare your trip? Please reply yes or no.", repeat=True, buttons=['Yes, continue', 'Not now'])
        elif cursor == 'language':
            for key, code in (('swahili', 'sw'), ('kiswahili', 'sw'), ('zulu', 'zu'), ('afrikaans', 'af'),
                              ('fran', 'fr'), ('portugu', 'pt'), ('english', 'en')):
                if key in low: brief['language'] = code; break
        elif cursor == 'traveler_type':
            brief['traveler_type'] = clean
            if market == 'B':
                brief['citizenship_in_destination'] = None
        elif cursor == 'purpose':
            brief['purpose'] = clean
        elif cursor == 'interests':
            brief['interests'] = [p.strip() for p in re.split(r',|\band\b|;', low) if p.strip()]
        elif cursor == 'dates':
            iso = re.findall(r'\d{4}-\d{2}-\d{2}', clean)
            if len(iso) >= 2: brief['start_date'], brief['end_date'] = iso[0], iso[1]
            elif len(iso) == 1: brief['start_date'] = iso[0]
            elif any(mn in low for mn in MONTHS) or 'season' in low: brief['season'] = clean
            else: brief['season'] = 'undecided'
        elif cursor == 'flex':
            brief['date_flex'] = 'fixed' if 'fix' in low else ('week' if 'week' in low else 'flexible')
        elif cursor == 'party':
            _parse_party(clean, brief)
            if not brief.get('adults'):
                return self._turn(cursor, brief, market, flags, "Sorry, how many adults are traveling? You can add children's ages in brackets.", repeat=True)
        elif cursor == 'budget':
            _parse_budget(clean, brief, phone)
            if not brief.get('budget_pp'):
                return self._turn(cursor, brief, market, flags, "Could you give me a number per person, and the currency?", repeat=True)
        elif cursor == 'style':
            brief['style'] = clean
        elif cursor == 'special':
            if re.search(r'diabet|medic|allerg|pregnan|heart|asthma|surgery|condition', low):
                flags.append('health')
                brief['special_needs'] = 'private follow-up by designer'   # never store medical detail
            else:
                brief['special_needs'] = clean
        elif cursor == 'passports':
            parts = re.split(r'\blive|\breside|\bbased', low, maxsplit=1)
            pp = _countries(parts[0]); res = _countries(parts[1]) if len(parts) > 1 else []
            brief['passports'] = pp
            brief['residence'] = res[0] if res else (pp[0] if pp else None)
            if market == 'B':
                brief['citizenship_in_destination'] = ('citizen' in low and ('kenya' in low or 'kenyan' in low)) or None
            if not brief['passports']:
                return self._turn(cursor, brief, market, flags, "Which country issued your passport, and which country do you live in?", repeat=True)
        elif cursor == 'contact':
            m = re.search(r'[\w\.-]+@[\w\.-]+\.\w+', clean)
            if m: brief['contact_email'] = m.group(0)
            name = re.split(r',|\band\b|\bat\b', clean)[0].strip()
            brief['contact_name'] = re.sub(r"(?i)^(i'm|i am|my name is|it's)\s+", '', name)
            brief['contact_time'] = clean
        elif cursor == 'summary':
            if is_yes(clean): return self._advance_to(cursor, 'done', brief, market, flags)
            return self._turn(cursor, brief, market, flags, "No problem. Tell me what you'd like to change and I'll update it.", repeat=True)
        nxt = STEPS[STEPS.index(cursor) + 1]
        return self._advance_to(cursor, nxt, brief, market, flags)

    # ---- helpers ----
    def _advance_to(self, cursor, nxt, brief, market, flags):
        if nxt == 'summary':
            return dict(message=self.summary(brief), buttons=['Looks right', 'Edit something'], cursor='summary',
                        asked=True, brief_updates=brief, flags=flags, done=False, handoff=False)
        if nxt == 'done':
            return dict(message="Thanks! A designer will send your first trip sketch soon. You can reply here anytime, and I'll keep your details saved.",
                        buttons=[], cursor='done', asked=True, brief_updates=brief, flags=flags, done=True, handoff=False)
        p = _prompt(nxt, market)
        msg, buttons = p
        return dict(message=msg, buttons=buttons, cursor=nxt, asked=True, brief_updates=brief,
                    flags=flags, done=False, handoff=False)

    def _turn(self, cursor, brief, market, flags, message, repeat=False, buttons=None):
        if repeat and cursor in PROMPTS and not buttons:
            q, b = _prompt(cursor, market)
            message = message + ' ' + q; buttons = b
        return dict(message=message, buttons=buttons or [], cursor=cursor, asked=True,
                    brief_updates=brief, flags=flags, done=False, handoff=False)

    def summary(self, b):
        when = b.get('start_date') and f"{b['start_date']} to {b.get('end_date', '?')}" or b.get('season')
        kids = f", children aged {b['children_ages']}" if b.get('children_ages') else ''
        return ("Here's what I have:\n"
                f"- Interests: {', '.join(b.get('interests', []))}\n- When: {when}\n"
                f"- Travelers: {b.get('adults')} adults{kids}\n- Budget: {b.get('budget_pp'):,.0f} {b.get('currency')} per person\n"
                f"- Style: {b.get('style')}\n- Passports: {', '.join(b.get('passports', []))}, living in {b.get('residence')}\n"
                "Is this right?")
