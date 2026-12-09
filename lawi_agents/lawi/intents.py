"""Small deterministic intent detectors shared by WhatsApp and web chat."""
import re

BOOKING = re.compile(
    r"\b(i('d| would)? (want|like|wish) to (book|reserve|confirm)|(can|could|may|shall) (i|we) (book|reserve)|(want|ready|ready to|let'?s|lets) (to )?book|book (it|this|that|now|the trip|our trip)|"
    r"reserve (it|this|my|our)|go ahead and book|confirm (my|the|our) booking|"
    r"(official|formal|binding|written|final|firm) (quote|quotation|price|offer)|(send|give|email|whatsapp) (me|us) (a|the|an|your) (quote|quotation|invoice|proposal)|"
    r"invoice|payment (link|details)|how (do|can) i pay|deposit)\b", re.I)


def detect_booking_intent(text):
    return bool(BOOKING.search(text or ''))
