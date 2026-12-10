"""Branded PDF quote (ReportLab). The designer supplies every figure: this module formats them and invents
nothing. It refuses a quote without line items, a total that does not equal the sum, or an expiry date."""
import io
from datetime import date
from decimal import Decimal, InvalidOperation

FOREST, GOLD, IVORY = '#1F4D3A', '#E8832A', '#FBF3E4'


class QuoteError(ValueError):
    pass


def _money(v):
    try: return Decimal(str(v)).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError): raise QuoteError(f'invalid amount: {v!r}')


def validate_quote(q):
    lines = q.get('lines') or []
    if not lines: raise QuoteError('a quote needs at least one line item')
    total = sum((_money(l['amount']) for l in lines), Decimal('0'))
    if q.get('total') is not None and _money(q['total']) != total: raise QuoteError('total does not equal the sum of the lines')
    if not q.get('valid_until'): raise QuoteError('a quote needs a valid_until date')
    if date.fromisoformat(q['valid_until']) < date.today(): raise QuoteError('valid_until is in the past')
    if not q.get('currency'): raise QuoteError('a quote needs a currency')
    return total


def render_quote_pdf(q, traveler_name='Traveler', reference='') -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    total = validate_quote(q)
    cur = q['currency'].upper()
    ss = getSampleStyleSheet()
    h = ParagraphStyle('h', parent=ss['Title'], textColor=colors.HexColor(FOREST), alignment=0, fontSize=22)
    sub = ParagraphStyle('s', parent=ss['Normal'], textColor=colors.HexColor(GOLD), fontSize=10)
    body = ParagraphStyle('b', parent=ss['Normal'], fontSize=10, leading=14)
    small = ParagraphStyle('sm', parent=ss['Normal'], fontSize=8, leading=11, textColor=colors.HexColor('#555555'))
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm, bottomMargin=18 * mm,
                            title=f'Lawi Travel quote {reference}'.strip(), author='Lawi Vacations and Safaris')
    el = [Paragraph('Lawi Vacations and Safaris', h), Paragraph('PERSONALISED QUOTE', sub), Spacer(1, 6 * mm),
          Paragraph(f"<b>Prepared for:</b> {traveler_name}<br/><b>Reference:</b> {reference or 'n/a'}<br/>"
                    f"<b>Valid until:</b> {q['valid_until']}", body), Spacer(1, 6 * mm)]
    if q.get('title'): el += [Paragraph(f"<b>{q['title']}</b>", body), Spacer(1, 3 * mm)]
    rows = [['Item', f'Amount ({cur})']] + [[Paragraph(l['description'], body), f"{_money(l['amount']):,.2f}"] for l in q['lines']]
    rows.append(['Total', f'{total:,.2f}'])
    t = Table(rows, colWidths=[125 * mm, 40 * mm])
    t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor(FOREST)), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                           ('ALIGN', (1, 0), (1, -1), 'RIGHT'), ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
                           ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor(IVORY)), ('LINEBELOW', (0, 0), (-1, -2), 0.25, colors.lightgrey),
                           ('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]))
    el += [t, Spacer(1, 5 * mm)]
    if q.get('exclusions'): el += [Paragraph('<b>Not included:</b> ' + ', '.join(q['exclusions']), body), Spacer(1, 3 * mm)]
    if q.get('notes'): el += [Paragraph(q['notes'], body), Spacer(1, 3 * mm)]
    el += [Spacer(1, 6 * mm), Paragraph('This quote was prepared by a Lawi Travel designer. Prices and availability are confirmed by the '
                                         'licensed operator who delivers your trip. It is not a booking until you confirm in writing.', small)]
    doc.build(el)
    return buf.getvalue()
