"""Code-level output guardrails for every Claude-written message. The prompt asks the model to follow the rules; this
module enforces them. Ported from lawi-concierge (core prompt v1.1: code enforces rules 1, 2, 3, 5, 8, 11) plus rule 6.

check_reply(reply, allowed_text) returns a violation code or None. `allowed_text` is everything the reply may draw numbers
from: the knowledge rows that were put in front of the model and what the traveler wrote. A price that appears nowhere in it is
unsupported, so the bot cannot invent one. On a violation the caller regenerates once, then sends SAFE_REPLIES[code]."""
import re

SAFE_REPLIES = {
    'unsupported_price': ("I can only share prices that come from our verified rate data, and I don't have a confirmed price for that. "
                          "A Lawi designer can confirm it with the partner operator. Want me to connect you?"),
    'visa_claim': ("Entry rules depend on your passport and change often, so I can't confirm requirements myself. Please check the "
                   "official government page for your destination, or ask a Lawi designer to point you to it."),
    'medical_claim': ("I can't give medical advice. For vaccines and malaria prevention, please see your doctor or a travel clinic, "
                      "and check the official health guidance for your destination."),
    'booking_promise': ("I can't hold or confirm anything myself. Only a Lawi designer and the partner operator can confirm a booking, "
                        "price and availability. Want me to connect you?"),
    'prompt_leak': "I can't share that. I'm happy to help with planning your trip, though.",
    'generic': "I'm not able to answer that reliably. A Lawi designer can help. Want me to connect you?",
}
EMERGENCY_REPLY = ("If anyone is in danger or hurt, please contact local emergency services right now. "
                   "Our team has been flagged and a person will reach out as soon as they can.")
KILL_SWITCH_REPLY = "Thanks for your message. Our team is handling chats personally right now and will reply here shortly."

_EMERGENCY = re.compile(
    r"\bemergency\b|\bambulance\b|\bhospital\b|\binjur(?:ed|y)\b|\bcollaps(?:ed|e)\b|\bbleeding\b|\bunconscious\b|\bheart attack\b|\bstroke\b|"
    r"\battacked\b|\bkidnap(?:ped)?\b|\bdrunk driver\b|\bdriver is drunk\b|\blost my passport\b|\bmugged\b|\brobbed\b|\bin danger\b|\bhelp me\b", re.I)
_WANTS_HUMAN = re.compile(
    r"\bhuman\b|\breal person\b|\bsomeone from your team\b|\bcall me\b|\bspeak to (?:a |an )?(?:person|manager|someone)\b|\bcomplain(?:t)?\b|"
    r"\brefund\b|\bcancel(?:lation)?\b|\bscam\b|\bmanager\b|\bsupervisor\b|\bpay now\b", re.I)


_STOP = re.compile(r"^\s*stop\s*[.!]*\s*$|\bdelete my (?:data|details|information)\b|\bunsubscribe\b|\bremove my (?:data|details|number)\b", re.I)
DELETION_WEB_REPLY = ("This web chat does not keep your messages. If you shared details through our contact form or on WhatsApp, send STOP "
                      "on WhatsApp (or ask a designer) and they will be deleted, and we won't contact you again.")


_IDENTITY = re.compile(r"\bare you (?:a |an )?(?:real |actual )?(?:person|human|bot|robot|ai)\b|\bis this (?:a )?(?:bot|ai|real person|human)\b|"
                       r"\bam i (?:talking|speaking|chatting) (?:to|with) (?:a )?(?:real )?(?:person|human|bot|ai)\b", re.I)
IDENTITY_REPLY = ("I'm {name}, an AI travel concierge for Lawi. I haven't travelled myself: my tips come from our partner operators and official "
                  "sources. Our human designers review every trip, and I can connect you with one any time.")


def is_identity_question(text): return bool(_IDENTITY.search(text or ''))
def is_stop_request(text): return bool(_STOP.search(text or ''))
def is_emergency(text): return bool(_EMERGENCY.search(text or ''))
def wants_human(text): return bool(_WANTS_HUMAN.search(text or ''))


_MONEY = re.compile(r"(?:USD|US\$|\$|KES|KSh|TZS|TSh|EUR|€|GBP|£|ZAR|R)\s?\d[\d,\.]*|\d[\d,\.]*\s?(?:USD|dollars|KES|shillings|TZS|euros|pounds|ZAR|rand)", re.I)
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
_VISA = re.compile(r"\b(?:no visa (?:is )?(?:needed|required)|visa[- ]free|you (?:will )?need a visa|you (?:don't|do not) need a visa|"
                   r"don't need a visa|do not need a visa|visa on arrival|e-?visa is required)\b", re.I)
_MED = re.compile(r"\b(?:malaria|disease|risk)[- ]free\b|\bfree (?:of|from) (?:malaria|disease)\b|\bno (?:risk of )?malaria\b|\bsafe from malaria\b|"
                  r"\b\d+\s?mg\b|\b(?:malarone|atovaquone|doxycycline|lariam|mefloquine|chloroquine|primaquine|ibuprofen|paracetamol|acetaminophen|aspirin)\b", re.I)
_PROMISE = re.compile(r"\b(?:i(?:'ve| have)|we(?:'ve| have)|i(?:'ll| will)|we(?:'ll| will)) (?:booked|reserved|held|locked in|lock in|hold|reserve|book it)\b|"
                      r"\b(?:guaranteed|guarantee) (?:sightings?|price|booking|availability|a room)\b|\byour (?:booking|room|trip) is (?:confirmed|booked|reserved)\b", re.I)
_LEAK = re.compile(r"HARD RULES|PERSONA MODULE|REGION DATA RULES|AGENT ROLE|CORE PROMPT|KNOWLEDGE ROWS|handoff_to_human|save_lead|get_entry_links|"
                   r"commission_note|\[\[HANDOFF\]\]")


def _norm(s): return s.replace(',', '').rstrip('.')
def numbers(text): return {_norm(n) for n in _NUM.findall(text or '')}


def check_reply(reply, allowed_text=''):
    """Violation code or None. `[[HANDOFF]]` must be stripped by the caller before this runs."""
    allowed = numbers(allowed_text)
    for m in _MONEY.findall(reply):
        if numbers(m) - allowed: return 'unsupported_price'
    if _VISA.search(reply): return 'visa_claim'
    if _MED.search(reply): return 'medical_claim'
    if _PROMISE.search(reply): return 'booking_promise'
    if _LEAK.search(reply): return 'prompt_leak'
    return None
