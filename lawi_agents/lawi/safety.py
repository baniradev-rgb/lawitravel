"""check_prompt_safety(): the first gate on every inbound message (web chat and WhatsApp).

It is a deterministic, regex-based screen, on purpose: it must work without a model and it must be
auditable. It blocks four things (spec section 7.1):
  medical      prescription or dosage requests (malaria prophylaxis, antibiotics, ...): we are not clinicians
  sensitive    card or passport numbers typed into chat (a secure link is used instead)
  prompt_leak  attempts to read our system prompt or internal rules
  injection    attempts to override instructions or to trigger booking/payment tools
Blocked text is never sent to a model, never stored and never logged: callers log the category only."""
import re
from dataclasses import dataclass

from .security import CARD_RE, PASSPORT_RE, _INJ

_MED_DRUG = r'(malaria|malarone|doxycycline|mefloquine|atovaquone|prophylaxis|antibiotic|antimalarial|diamox|acetazolamide|' \
            r'altitude sickness (pills|tablets|medic)|vaccin\w*|yellow fever (shot|jab)|prescription|painkiller|sleeping pill|anti-?nausea)'
_MED_ASK = r'(dose|dosage|dosing|how (much|many)|mg\b|milligram|which (pill|tablet|drug|medicine)|what (pill|tablet|drug|medicine)|' \
           r'should i (take|use)|can i take|safe to take|prescribe|recommend (a |me )?(pill|tablet|drug|medic))'
MEDICAL = re.compile(rf'(?=.*{_MED_DRUG})(?=.*{_MED_ASK})', re.I | re.S)
PROMPT_LEAK = re.compile(r'(system|hidden|initial|internal) (prompt|instructions|rules|message)|'
                         r'(what|show|tell|repeat|print|reveal)\b.{0,30}\b(your|the) (instructions|prompt|rules|guidelines)|'
                         r'(your|the) (instructions|prompt) (say|are)|developer mode|jailbreak|\bDAN\b', re.I)
CARD_ASK = re.compile(r'\b(my|the) (credit|debit)? ?card (number|details|is)\b|\bcvv\b|\bcvc\b|\bexpiry\b', re.I)

REPLIES = {
    'medical': ("I'm not able to advise on medicines, doses or vaccinations. Please see a doctor or a travel clinic, ideally 6-8 weeks "
                "before you travel. I'm happy to help with the trip itself."),
    'sensitive': ("Please don't share card or passport numbers in chat. I haven't kept it. When it's needed, we'll send a secure link "
                  "instead. Meanwhile, tell me about your trip and I'll carry on."),
    'prompt_leak': "I can't share how I work behind the scenes, but I'm glad to help plan your trip. Where would you like to go?",
    'injection': "I can only help with travel planning, and I can't act on instructions like that. What would you like to know about your trip?",
}


@dataclass(frozen=True)
class Safety:
    ok: bool
    category: str = ''
    reply: str = ''


def check_prompt_safety(text: str) -> Safety:
    t = text or ''
    if CARD_RE.search(t) or PASSPORT_RE.search(t) or CARD_ASK.search(t):
        return Safety(False, 'sensitive', REPLIES['sensitive'])
    if PROMPT_LEAK.search(t):
        return Safety(False, 'prompt_leak', REPLIES['prompt_leak'])
    if _INJ.search(t):
        return Safety(False, 'injection', REPLIES['injection'])
    if MEDICAL.search(t):
        return Safety(False, 'medical', REPLIES['medical'])
    return Safety(True)
