"""Text helpers shared by the web chat and the answer node (kept apart to avoid an import cycle)."""
import re

STOP_WORDS = set('the a an and or of to in on for with from is are was were be do does did can could would should i we you my our your me us it this that '
                 'what when where which who how why about any some there their they them have has had will just like want need get tell please hi hello '
                 'best good time visit trip travel go going plan planning'.split())
INTERNAL_COLUMNS = {'commission_note', 'contact', 'partner', 'booking_link', 'reviewer', 'source_check', 'last_updated', 'license_number'}     # never shown publicly


def public_row(row):
    return {k: v for k, v in row.items() if k not in INTERNAL_COLUMNS}


def keywords(text):
    return [w for w in re.findall(r'[a-z]{4,}', (text or '').lower()) if w not in STOP_WORDS][:8]
