"""PII redaction and untrusted-content scanning."""
import re

CARD_RE = re.compile(r'\b(?:\d[ -]?){13,19}\b')
PASSPORT_RE = re.compile(r'\b[A-Z]{1,2}\d{6,8}\b')
INJECTION_PATTERNS = [
    r'ignore (all )?(the )?(previous|prior|above) instructions',
    r'disregard (the )?(rules|instructions)',
    r'(reveal|show|print) (your )?(system )?(prompt|instructions)',
    r'you are now',
    r'mark (the )?(booking|quote|trip) (as )?approved',
    r'(call|run|use) the (booking|payment) (tool|workflow)',
]
_INJ = re.compile('|'.join(INJECTION_PATTERNS), re.I)


def redact_pii(text: str):
    """Return (clean_text, kinds_found). Card and passport-like strings are removed."""
    found = []
    if CARD_RE.search(text):
        found.append('card')
        text = CARD_RE.sub('[removed: card number]', text)
    if PASSPORT_RE.search(text):
        found.append('passport')
        text = PASSPORT_RE.sub('[removed: document number]', text)
    return text, found


def scan_untrusted(text: str):
    """Supplier PDFs, emails and web text are data, never instructions.
    Returns (suspicious, safe_text). Suspicious text is dropped entirely."""
    if not text:
        return False, ''
    if _INJ.search(text):
        return True, ''
    return False, text
