"""Designer quotes: validation, the money maths (Decimal, server side, authoritative) and the two renderings
sent to travelers: a branded PDF and a 1080x1080 image card. The dashboard shows live totals while the designer
edits, but the totals in a sent document are always recomputed here from the line items, never trusted from the browser.

Formulas (Designer Review & Quotation Dashboard Specification, section 4):
  net = sum of included line items; commission = round(net x pct); total = net + commission;
  per person = round(total / pax); deposit = round(total x deposit_pct) + fee."""
import io, os, re
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'assets')
FOREST, GOLD, IVORY, ORANGE = '#1F4D3A', '#C8962E', '#FBF3E4', '#E8832A'
FTC_FREE_DISCLAIMER = ('Lawi Vacations & Safaris connects travelers with licensed partner operators and does not operate safaris itself. '
                       'Prices and availability are confirmed by the operator. This is not a booking until you confirm in writing.')


class QuoteError(ValueError):
    pass


def _dec(v, what='amount'):
    try:
        d = Decimal(str(v))
    except (InvalidOperation, ValueError):
        raise QuoteError(f'invalid {what}: {v!r}')
    if not d.is_finite() or d < 0 or d > Decimal('10000000'):
        raise QuoteError(f'{what} out of range')
    return d


def _r0(d):
    return d.quantize(Decimal('1'), rounding=ROUND_HALF_UP)


def _s(v, n):
    return re.sub(r'\s+', ' ', str(v or '')).strip()[:n]


def normalize_quote(q, today=None):
    """Returns a clean copy or raises QuoteError. Nothing here is invented: every field comes from the designer."""
    today = today or date.today()
    partners = []
    for p in (q.get('partners') or [])[:8]:
        items = [{'title': _s(i.get('title'), 200), 'notes': _s(i.get('notes'), 200), 'amount': str(_dec(i.get('amount', i.get('price', 0)), 'item amount')),
                  'included': bool(i.get('included', True))} for i in (p.get('items') or [])[:60]]
        if any(not i['title'] for i in items): raise QuoteError('every line item needs a description')
        partners.append({'name': _s(p.get('name'), 120), 'license_no': _s(p.get('license_no') or p.get('license'), 80), 'items': items})
    if not any(i['included'] for p in partners for i in p['items']): raise QuoteError('include at least one line item')
    if any(not p['name'] for p in partners): raise QuoteError('every partner needs a name')
    out = {'ref': _s(q.get('ref'), 40), 'traveler_name': _s(q.get('traveler_name'), 120) or 'Traveler', 'persona': _s(q.get('persona'), 20),
           'corridor': _s(q.get('corridor'), 200), 'dates': _s(q.get('dates'), 100), 'currency': _s(q.get('currency') or 'USD', 3).upper(),
           'pax': int(q.get('pax') or 0), 'partners': partners, 'exclusions': [_s(e, 200) for e in (q.get('exclusions') or []) if _s(e, 200)][:20],
           'commission_pct': str(_dec(q.get('commission_pct', 15), 'commission')), 'deposit_pct': str(_dec(q.get('deposit_pct', 30), 'deposit')),
           'deposit_fee': str(_dec(q.get('deposit_fee', 0), 'deposit fee')), 'show_commission': bool(q.get('show_commission', True)),
           'payment_instructions': _s(q.get('payment_instructions'), 600), 'notes': _s(q.get('notes'), 1000),
           'designer_name': _s(q.get('designer_name'), 80), 'valid_until': _s(q.get('valid_until'), 10)}
    if not 1 <= out['pax'] <= 40: raise QuoteError('pax must be between 1 and 40')
    if len(out['currency']) != 3: raise QuoteError('currency must be a 3 letter code')
    if not 0 <= Decimal(out['commission_pct']) <= 25: raise QuoteError('commission must be between 0 and 25 percent')
    if not 0 <= Decimal(out['deposit_pct']) <= 100: raise QuoteError('deposit percent must be between 0 and 100')
    try: vu = date.fromisoformat(out['valid_until'])
    except ValueError: raise QuoteError('valid_until must be a date (YYYY-MM-DD)')
    if vu < today: raise QuoteError('valid_until is in the past')
    return out


def compute_totals(q):
    net = sum((Decimal(i['amount']) for p in q['partners'] for i in p['items'] if i['included']), Decimal('0'))
    comm = _r0(net * Decimal(q['commission_pct']) / 100)
    total = net + comm
    pp = _r0(total / q['pax'])
    deposit = (_r0(total * Decimal(q['deposit_pct']) / 100) + Decimal(q['deposit_fee'])) if total > 0 else Decimal('0')
    subtotals = [str(sum((Decimal(i['amount']) for i in p['items'] if i['included']), Decimal('0'))) for p in q['partners']]
    f = lambda d: float(d)
    return {'net': f(net), 'commission': f(comm), 'total': f(total), 'per_person': f(pp), 'deposit': f(deposit),
            'partner_subtotals': [float(x) for x in subtotals]}


def money(v, cur='USD'):
    sym = {'USD': '$', 'GBP': '£', 'EUR': '€'}.get(cur)
    n = f'{v:,.0f}' if float(v).is_integer() else f'{v:,.2f}'
    return f'{sym}{n}' if sym else f'{cur} {n}'


def _clip(text, n): return text if len(text) <= n else text[:n - 1] + '…'


# ------------------------------------------------------------------ PDF
def render_pdf(q) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image, KeepTogether
    from xml.sax.saxutils import escape as esc
    t = compute_totals(q); cur = q['currency']; ss = getSampleStyleSheet()
    H = ParagraphStyle('h', parent=ss['Title'], fontName='Times-Bold', textColor=colors.HexColor(FOREST), alignment=0, fontSize=22, leading=26)
    K = ParagraphStyle('k', parent=ss['Normal'], textColor=colors.HexColor('#B35A0F'), fontSize=9, leading=12, fontName='Helvetica-Bold')
    B = ParagraphStyle('b', parent=ss['Normal'], fontSize=10, leading=14)
    SM = ParagraphStyle('sm', parent=ss['Normal'], fontSize=8, leading=11, textColor=colors.HexColor('#555555'))
    PH = ParagraphStyle('ph', parent=B, fontName='Helvetica-Bold', textColor=colors.white)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=14 * mm, bottomMargin=16 * mm,
                            title=f"Lawi quote {q['ref']}".strip(), author='Lawi Vacations & Safaris')
    el = []
    head = [[Image(os.path.join(ASSETS, 'logo-emblem.png'), width=22 * mm, height=21.5 * mm),
             [Paragraph('Lawi Vacations &amp; Safaris', H), Paragraph('PERSONALISED SAFARI QUOTE · lawitravel.com', K)]]]
    ht = Table(head, colWidths=[28 * mm, 144 * mm]); ht.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('LEFTPADDING', (0, 0), (-1, -1), 0)]))
    el += [ht, Spacer(1, 4 * mm)]
    meta = [f"<b>Prepared for:</b> {esc(q['traveler_name'])}", f"<b>Reference:</b> {esc(q['ref'] or 'n/a')}", f"<b>Valid until:</b> {esc(q['valid_until'])}"]
    if q['corridor']: meta.append(f"<b>Trip:</b> {esc(q['corridor'])}")
    if q['dates']: meta.append(f"<b>Dates:</b> {esc(q['dates'])} · {q['pax']} traveler{'s' if q['pax'] != 1 else ''}")
    else: meta.append(f"<b>Travelers:</b> {q['pax']}")
    if q['designer_name']: meta.append(f"<b>Prepared by:</b> {esc(q['designer_name'])}, Safari Designer")
    el += [Paragraph('<br/>'.join(meta), B), Spacer(1, 5 * mm)]
    for p, sub in zip(q['partners'], t['partner_subtotals']):
        inc = [i for i in p['items'] if i['included']]
        if not inc: continue
        lic = f"Licence: {esc(p['license_no'])}" if p['license_no'] else 'Licence: to be confirmed by the operator'
        rows = [[Paragraph(f"{esc(p['name'])} <font size=8>· {lic}</font>", PH), '']]
        for i in inc:
            rows.append([Paragraph(esc(i['title']) + (f"<br/><font size=8 color='#666666'>{esc(i['notes'])}</font>" if i['notes'] else ''), B), f"{float(i['amount']):,.2f}"])
        rows.append([Paragraph('<b>Partner subtotal</b>', B), f'{sub:,.2f}'])
        tb = Table(rows, colWidths=[132 * mm, 40 * mm], repeatRows=1)
        tb.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor(FOREST)), ('SPAN', (0, 0), (1, 0)), ('ALIGN', (1, 1), (1, -1), 'RIGHT'),
                                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('LINEBELOW', (0, 1), (-1, -2), 0.25, colors.lightgrey),
                                ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor(IVORY)), ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor(FOREST))]))
        el += [tb, Spacer(1, 4 * mm)]
    fin = []
    if q['show_commission']:
        fin += [['Partner net total', money(t['net'], cur)], [f"Lawi referral commission ({float(q['commission_pct']):g}%)", money(t['commission'], cur)]]
    fin += [['Total official quote', money(t['total'], cur)], [f"Per person sharing ({q['pax']} pax)", money(t['per_person'], cur)],
            [f"Suggested deposit ({float(q['deposit_pct']):g}%)" + (' incl. fees' if float(q['deposit_fee']) else ''), money(t['deposit'], cur)]]
    tot_row = 2 if q['show_commission'] else 0
    ft = Table(fin, colWidths=[110 * mm, 62 * mm])
    ft.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), colors.HexColor(IVORY)), ('BOX', (0, 0), (-1, -1), 1, colors.HexColor(GOLD)), ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
                            ('FONTNAME', (0, tot_row), (-1, tot_row), 'Helvetica-Bold'), ('FONTSIZE', (0, tot_row), (-1, tot_row), 12), ('TOPPADDING', (0, 0), (-1, -1), 5), ('BOTTOMPADDING', (0, 0), (-1, -1), 5)]))
    el += [KeepTogether([ft]), Spacer(1, 4 * mm)]
    if q['exclusions']: el += [Paragraph('<b>Not included:</b> ' + esc(', '.join(q['exclusions'])), B), Spacer(1, 2 * mm)]
    if q['notes']: el += [Paragraph(esc(q['notes']), B), Spacer(1, 2 * mm)]
    if q['payment_instructions']: el += [Paragraph('<b>How to pay your deposit</b><br/>' + esc(q['payment_instructions']).replace('\n', '<br/>'), B), Spacer(1, 2 * mm)]
    el += [Spacer(1, 4 * mm), Paragraph(esc(FTC_FREE_DISCLAIMER) + ' Please confirm entry requirements on official government portals.', SM)]
    doc.build(el)
    return buf.getvalue()


# ------------------------------------------------------------------ image card (1080 x 1080)
def _font(size, bold=False, serif=False):
    from PIL import ImageFont
    names = [('DejaVuSerif-Bold.ttf' if bold else 'DejaVuSerif.ttf')] if serif else [('DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf')]
    for base in ('/usr/share/fonts/truetype/dejavu', '/usr/share/fonts/dejavu', '/usr/share/fonts/TTF'):
        for n in names:
            if os.path.exists(os.path.join(base, n)): return ImageFont.truetype(os.path.join(base, n), size)
    return ImageFont.load_default(size)


def _wrap(draw, text, font, width):
    lines, cur = [], ''
    for w in text.split():
        trial = (cur + ' ' + w).strip()
        if draw.textlength(trial, font=font) <= width: cur = trial
        else:
            if cur: lines.append(cur)
            cur = w
    return lines + ([cur] if cur else [])


def render_image(q) -> bytes:
    from PIL import Image, ImageDraw
    t = compute_totals(q); cur = q['currency']; S = 1080
    im = Image.new('RGB', (S, S), FOREST); d = ImageDraw.Draw(im)
    d.rounded_rectangle((28, 28, S - 28, S - 28), radius=28, outline=GOLD, width=3)
    em = Image.open(os.path.join(ASSETS, 'logo-emblem.png')).convert('RGBA'); em.thumbnail((120, 120)); im.paste(em, ((S - em.width) // 2, 52), em)
    def ctext(y, text, font, fill):
        d.text(((S - d.textlength(text, font=font)) / 2, y), text, font=font, fill=fill)
    ctext(178, 'LAWI VACATIONS & SAFARIS', _font(34, True, True), GOLD)
    ctext(222, 'PERSONALISED QUOTE', _font(20, True), ORANGE)
    y = 272
    first = q['traveler_name'].split()[0] if q['traveler_name'] else 'Traveler'
    ctext(y, f'Prepared for {first}', _font(30, False, True), IVORY); y += 46
    sub = ' · '.join(x for x in (q['corridor'], q['dates'], f"{q['pax']} pax") if x)
    for ln in _wrap(d, sub, _font(24), 900)[:2]: ctext(y, ln, _font(24), '#E9DFC8'); y += 34
    y += 12; d.line((120, y, S - 120, y), fill=GOLD, width=1); y += 22
    inc = [i['title'] for p in q['partners'] for i in p['items'] if i['included']]
    f = _font(23)
    shown = 0
    for title in inc[:6]:
        ln = _wrap(d, title, f, 800)
        d.text((130, y), '•', font=f, fill=GOLD); d.text((158, y), _clip(ln[0], 80) + ('…' if len(ln) > 1 and not ln[0].endswith('…') else ''), font=f, fill=IVORY); y += 34; shown += 1
    if len(inc) > shown: d.text((158, y), f'+ {len(inc) - shown} more included (full details in the PDF)', font=_font(20), fill='#C9D8CF'); y += 34
    by = max(y + 30, 600)
    d.rounded_rectangle((90, by, S - 90, by + 200), radius=20, fill=IVORY, outline=GOLD, width=2)
    ctext(by + 16, 'TOTAL OFFICIAL QUOTE', _font(19, True), '#B35A0F')
    ctext(by + 46, money(t['total'], cur), _font(64, True, True), FOREST)
    ctext(by + 128, f"{money(t['per_person'], cur)} per person sharing", _font(26, True), '#1A2B22')
    ctext(by + 164, f"Suggested {float(q['deposit_pct']):g}% deposit: {money(t['deposit'], cur)}", _font(22), '#44544B')
    fy = by + 222
    lics = [f"{p['name']} · Lic. {p['license_no']}" for p in q['partners'] if p['license_no'] and any(i['included'] for i in p['items'])][:2]
    for l in lics: ctext(fy, _clip(l, 70), _font(19), '#C9D8CF'); fy += 26
    ctext(S - 100, f"Valid until {q['valid_until']} · Final prices confirmed by the licensed operator", _font(18), '#C9D8CF')
    ctext(S - 70, 'lawitravel.com', _font(20, True), GOLD)
    buf = io.BytesIO(); im.save(buf, 'PNG', optimize=True); return buf.getvalue()
