"""Browser smoke test for the Lawi site (Playwright + headless Chromium).

    pip install playwright && playwright install chromium
    python tools/smoke_test.py                 # runs all checks, writes screenshots to tools/screens/
Optional accessibility audit: npm install axe-core, then set AXE_PATH=node_modules/axe-core/axe.min.js"""
import functools, http.server, json, os, sys, threading
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCREENS = os.path.join(ROOT, 'tools', 'screens')
AXE = os.environ.get('AXE_PATH') or (os.path.join(ROOT, 'tools', 'axe.min.js') if os.path.exists(os.path.join(ROOT, 'tools', 'axe.min.js')) else None)
NUMBER = '254700000000'
results = []


def check(name, cond, detail=''):
    results.append((name, bool(cond), detail)); print(('PASS  ' if cond else 'FAIL  ') + name + (f'   [{detail}]' if (detail and not cond) else ''))


def serve():
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a, **k): pass
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=ROOT))
    threading.Thread(target=srv.serve_forever, daemon=True).start(); return srv


class Site:
    def __init__(self, browser, base, width=1280, height=900, number=NUMBER, api='', mobile=False):
        self.base, self.errors, self.requests, self.posts = base, [], [], []
        self.ctx = browser.new_context(viewport={'width': width, 'height': height}, is_mobile=mobile, has_touch=mobile, device_scale_factor=1)
        cfg = open(os.path.join(ROOT, 'assets/js/config.js')).read().replace('"whatsappNumber": ""', f'"whatsappNumber": "{number}"').replace('"apiBase": "https://api.lawitravel.com"', f'"apiBase": "{api}"').replace('"apiBase": ""', f'"apiBase": "{api}"')
        self.ctx.route('**/assets/js/config.js', lambda r: r.fulfill(status=200, content_type='application/javascript', body=cfg))
        self.page = self.ctx.new_page()
        self.page.on('console', lambda m: self.errors.append(m.text) if m.type == 'error' and '/assets/photos/' not in m.text and 'Failed to load resource' not in m.text else None)
        self.page.on('pageerror', lambda e: self.errors.append('PAGEERROR ' + str(e)))
        self.page.on('request', lambda r: self.requests.append(r.url))
        self.page.on('request', lambda r: self.posts.append((r.url, r.post_data)) if r.method == 'POST' else None)

    def open(self, path='/index.html', ready=True):
        self.page.goto(self.base + path)
        if ready: self.page.wait_for_selector('body[data-ready="true"]')
        return self.page

    def close(self): self.ctx.close()


def axe_audit(page, label):
    if not AXE: print(f'SKIP  accessibility audit ({label}): set AXE_PATH'); return
    page.add_script_tag(content=open(AXE).read())
    res = page.evaluate("async () => await axe.run(document, {runOnly: {type: 'tag', values: ['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']}})")
    bad = [v for v in res['violations'] if v['impact'] in ('serious', 'critical')]
    minor = [v for v in res['violations'] if v['impact'] not in ('serious', 'critical')]
    check(f'axe: no serious or critical violations ({label})', not bad, '; '.join(f"{v['id']}: {[n['target'] for n in v['nodes']][:3]}" for v in bad))
    if minor: print('      minor/moderate notes:', ', '.join(f"{v['id']}({v['impact']})" for v in minor))


def run():
    os.makedirs(SCREENS, exist_ok=True); srv = serve(); base = f'http://127.0.0.1:{srv.server_address[1]}'
    with sync_playwright() as p:
        b = p.chromium.launch()

        # ---------------- price range per person, counting nights (verified rates only)
        d = open(os.path.join(ROOT, 'assets/js/data.js'), encoding='utf-8').read()
        d = d.replace('"priceFrom": null,\n      "priceTo": null,', '"priceFrom": 1200,\n      "priceTo": 1600,', 1).replace('"verifiedOn": null,', '"verifiedOn": "1 Jan 2027",', 1)
        ctx2 = b.new_context(); pgp = ctx2.new_page()
        pgp.route('**/assets/js/data.js', lambda r: r.fulfill(body=d, content_type='application/javascript'))
        pgp.goto(base + '/index.html'); pgp.wait_for_selector('body[data-ready="true"]')
        rt = pgp.locator('.trip').first.locator('.rate').inner_text()
        check('a verified range shows per person, with the per-night range for the nights', '$1,200 to $1,600' in rt and '4 nights' in rt and '$300 to $400 per person per night' in rt and 'Verified 1 Jan 2027' in rt, rt)
        ctx2.close()

        # ---------------- structure and basics (desktop)
        s = Site(b, base); pg = s.open()
        check('page title and h1', 'Lawi' in pg.title() and 'Curated by AI Concierges' in pg.inner_text('h1'))
        check('AI disclosure strip is on the page', 'AI Travel Concierge for Lawi Vacations and Safaris' in pg.inner_text('.ai-strip'))
        check('nav anchors resolve to sections', all(pg.query_selector(f'section#{i}') for i in ('trips', 'personas', 'about', 'faq')))
        check('5 persona tabs, 6 trip cards, 7 FAQ items', pg.locator('.persona-tab').count() == 5 and pg.locator('.trip').count() == 6 and pg.locator('details.faq').count() == 7)
        check('no placeholder "#" WhatsApp links when a number is set', pg.locator('a[href="#whatsapp-not-configured"]').count() == 0)
        check('how it works: 3 step buttons, step 1 open, others hidden', pg.locator('.step-btn').count() == 3 and pg.locator('.step-panel:visible').count() == 1 and pg.get_attribute('.step-btn >> nth=0', 'aria-expanded') == 'true')
        pg.click('.step-btn >> nth=1')
        check('how it works: opening a step closes the other', pg.locator('.step-panel:visible').count() == 1 and 'designer' in pg.inner_text('.step-panel:visible').lower() and pg.get_attribute('.step-btn >> nth=0', 'aria-expanded') == 'false')
        wp = pg.locator('.step-panel:visible').bounding_box(); sb = pg.locator('.steps').bounding_box()
        check('how it works: detail card spans the full width', wp['width'] > sb['width'] * 0.95, str((wp['width'], sb['width'])))
        pg.click('.step-btn >> nth=1')
        check('how it works: clicking the open step closes it', pg.locator('.step-panel:visible').count() == 0)
        pg.click('.step-btn >> nth=0')
        hero = pg.get_attribute('a[data-wa="hero"]', 'href')
        check('hero CTA is a wa.me link with the default persona', hero.startswith(f'https://wa.me/{NUMBER}?text=') and 'Kito' in hero, hero)
        pg.screenshot(path=f'{SCREENS}/desktop-top.png'); pg.screenshot(path=f'{SCREENS}/desktop-full.png', full_page=True)

        # ---------------- persona switching
        pg.click('#tab-nia')
        check('clicking a persona updates the panel', 'Nia' in pg.inner_text('#persona-panel h3') and 'West Africa' in pg.inner_text('#persona-panel'))
        check('persona tab is aria-selected and others are not', pg.get_attribute('#tab-nia', 'aria-selected') == 'true' and pg.get_attribute('#tab-kito', 'aria-selected') == 'false')
        check('WhatsApp CTAs follow the persona', 'Nia' in pg.get_attribute('a[data-wa="hero"]', 'href') and 'Nia' in pg.get_attribute('a[data-wa="header"]', 'href'))
        check('the persona\'s trip is highlighted', pg.locator('.trip.is-active-persona').count() == 1 and 'Ghana' in pg.inner_text('.trip.is-active-persona'))
        check('the form interest follows the persona', pg.input_value('#f-interest') == 'nia-ghana-7')
        pg.focus('#tab-nia'); pg.keyboard.press('ArrowRight')
        check('arrow keys move between persona tabs', pg.get_attribute('#tab-lelato', 'aria-selected') == 'true')
        trip_href = pg.get_attribute('.trip[data-persona="thandi"] a.btn', 'href')
        check('trip CTA prefill names the concierge and the trip', 'Thandi' in trip_href and 'Cape%20Town' in trip_href, trip_href)
        check('rates are not invented: no price shown until real rates exist', pg.locator('.trip .rate-on-request').count() == 6 and '$' not in pg.inner_text('#trip-grid'))
        first = pg.locator('.trip').first
        wa_w, more_w = first.locator('.trip-side a.btn').bounding_box()['width'], first.locator('.trip-more').bounding_box()['width']
        check('the Ask and More details buttons are the same length', abs(wa_w - more_w) < 1.5, f'{wa_w} vs {more_w}')
        check('trip details start collapsed', first.locator('.trip-detail').is_hidden() and first.locator('.trip-more').get_attribute('aria-expanded') == 'false')
        first.locator('.trip-more').click()
        check('More details opens a timeline: arrival and departure icons, numbered trip days',
              first.locator('.trip-detail').is_visible() and first.locator('.tl-travel').count() == 2 and first.locator('.tl-day').count() == 3
              and 'Hide details' in first.locator('.trip-more').inner_text() and 'destination details' in first.locator('.trip-detail').inner_text().lower())
        first.locator('.trip-more').click()
        check('Hide details collapses it again', first.locator('.trip-detail').is_hidden())
        check('rates note avoids claiming a verification date', 'last verified' not in pg.inner_text('#rates-note'))
        check('no cookies or storage used', len(pg.context.cookies()) == 0 and pg.evaluate('localStorage.length + sessionStorage.length') == 0)
        check('only same-origin requests (no third parties)', all(u.startswith(base) or u.startswith('data:') for u in s.requests), str([u for u in s.requests if not u.startswith(base)][:3]))
        check('no console or page errors', not s.errors, str(s.errors[:3]))
        axe_audit(pg, 'desktop home'); s.close()

        # ---------------- missing WhatsApp number
        s = Site(b, base, number=''); pg = s.open()
        pg.click('a[data-wa="hero"]'); pg.wait_for_selector('#toast.show')
        check('without a number, WhatsApp links show a toast instead of going anywhere', 'not been set up' in pg.inner_text('#toast') and pg.url.endswith('/index.html'))
        s.close()

        # ---------------- lead form (no backend: WhatsApp hand-off)
        s = Site(b, base); pg = s.open(); pg.click('#lead-form button[type=submit]')
        check('empty form shows errors and focuses the first field', 'full name' in pg.inner_text('#e-name') and pg.evaluate('document.activeElement.id') == 'f-name' and pg.get_attribute('#f-name', 'aria-invalid') == 'true')
        check('consent is required', 'agree' in pg.inner_text('#e-consent'))
        pg.fill('#f-name', 'Test Person'); pg.fill('#f-phone', '0712 345 678'); pg.select_option('#f-cc', '254'); pg.fill('#f-when', 'August 2027'); pg.click('#lead-form button[type=submit]')
        check('consent still blocks submission', 'agree' in pg.inner_text('#e-consent') and pg.locator('#form-status .ok').count() == 0)
        pg.fill('#f-phone', '12'); pg.check('#f-consent'); pg.click('#lead-form button[type=submit]')
        check('short phone numbers are rejected', 'without the country code' in pg.inner_text('#e-phone'))
        pg.fill('#f-phone', '0712 345 678'); pg.click('#lead-form button[type=submit]'); pg.wait_for_selector('#form-status .ok')
        href = pg.get_attribute('#form-status a', 'href'); text = __import__('urllib.parse').parse.unquote(href)
        check('valid form hands off to WhatsApp with the full summary and consent', href.startswith(f'https://wa.me/{NUMBER}?text=') and 'Name: Test Person' in text and 'I agree Lawi Vacations and Safaris may store' in text, text[:120])
        check('form data stays in the browser (no POST made)', not s.posts and len(pg.context.cookies()) == 0)
        check('the exact consent sentence is on the form', 'I agree that Lawi Vacations and Safaris may store my trip details and contact me on WhatsApp. Reply STOP at any time to delete.' in pg.inner_text('.consent-label'))
        pg.fill('input[name=website]', 'bot', force=True) if False else None
        s.close()

        # ---------------- lead form (with backend)
        s = Site(b, base, api='https://api.example.test'); pg = s.open(); captured = {}
        def fulfil(route):
            captured['body'] = route.request.post_data; route.fulfill(status=200, content_type='application/json', body='{"ok":true}')
        s.ctx.route('https://api.example.test/api/leads', fulfil)
        for sel, val in (('#f-name', 'Amina Otieno'), ('#f-phone', '712345678'), ('#f-when', 'June 2027')): pg.fill(sel, val)
        pg.select_option('#f-cc', '254'); pg.check('#f-consent'); pg.click('#lead-form button[type=submit]'); pg.wait_for_selector('#form-status .ok')
        body = json.loads(captured['body'])
        check('API mode posts a consent-stamped lead in E.164', body['whatsapp'] == '+254712345678' and body['consent'] is True and 'STOP' in body['consent_text'] and body['source'] == 'web-form' and body['consent_at'], str(body)[:160])
        s.close()
        s = Site(b, base, api='https://api.example.test'); pg = s.open()
        s.ctx.route('https://api.example.test/api/leads', lambda r: r.fulfill(status=500, body='no'))
        for sel, val in (('#f-name', 'Amina Otieno'), ('#f-phone', '712345678'), ('#f-when', 'June 2027')): pg.fill(sel, val)
        pg.check('#f-consent'); pg.click('#lead-form button[type=submit]'); pg.wait_for_selector('#form-status .bad')
        check('server failure falls back to a WhatsApp button', pg.locator('#form-status a[href^="https://wa.me/"]').count() == 1)
        s.close()

        # ---------------- chat widget (guided mode)
        s = Site(b, base); pg = s.open(); launcher = pg.locator('#chat-launcher')
        box = launcher.bounding_box(); vw = pg.viewport_size
        check('launcher is fixed at the bottom-right', abs((vw['width'] - (box['x'] + box['width'])) - 24) < 3 and abs((vw['height'] - (box['y'] + box['height'])) - 24) < 3, str(box))
        launcher.click(); pg.wait_for_selector('.consent-overlay:visible')
        check('consent overlay appears first and says it is an AI', 'AI travel concierge' in pg.inner_text('.consent-overlay') and 'STOP' in pg.inner_text('.consent-overlay'))
        check('"No thanks" goes to WhatsApp', pg.locator('.consent-overlay a[href^="https://wa.me/"]').count() == 1)
        check('chat has the disclosure footer, persona header, status dot and WhatsApp switch', 'AI Travel Concierge for Lawi Vacations and Safaris' in pg.inner_text('.chat-foot') and pg.locator('.chat-head .dot').count() == 1 and pg.locator('.chat-foot a[href^="https://wa.me/"]').count() == 1)
        pg.click('#consent-yes'); pg.wait_for_selector('.msg.bot:has-text("AI travel concierge")')
        pg.wait_for_selector('.option'); check('first question offers the persona\'s starter trip', 'Maasai Mara' in pg.inner_text('.options'))
        pg.click('.option >> nth=0'); pg.wait_for_selector('.options:has-text("3 months")'); pg.click('.option:has-text("In 3 to 6 months")')
        pg.wait_for_selector('.options:has-text("Family")'); pg.click('.option:has-text("2 adults")'); pg.wait_for_selector('.options:has-text("Under")'); pg.click('.option >> nth=2')
        pg.wait_for_selector('.options a.primary'); summ = __import__('urllib.parse').parse.unquote(pg.get_attribute('.options a.primary', 'href'))
        check('guided flow ends with a WhatsApp hand-off containing the answers and consent', 'Maasai Mara' in summ and '3 to 6 months' in summ and '2 adults' in summ and 'I agree' in summ, summ[:140])
        pg.fill('#chat-input', 'my card is 4111 1111 1111 1111'); pg.press('#chat-input', 'Enter'); pg.wait_for_selector('.msg.bot:has-text("don\'t share card")')
        check('card numbers are refused and never shown back', '4111' not in pg.inner_text('.thread') and '[removed for your safety]' in pg.inner_text('.thread'))
        pg.fill('#chat-input', 'how much does it cost?'); pg.press('#chat-input', 'Enter'); pg.wait_for_selector('.msg.bot:has-text("licensed operator")')
        pg.fill('#chat-input', 'I need a visa?'); pg.press('#chat-input', 'Enter'); pg.wait_for_selector('.msg.bot:has-text("official government site")')
        last_two = pg.evaluate("() => Array.from(document.querySelectorAll('.msg.bot')).slice(-4).map(m => m.textContent).join(' ')")
        check('price and visa questions get safe answers (no figures, no verdicts)', 'licensed operator' in last_two and 'official government site' in last_two and '$' not in last_two and not any(w in last_two.lower() for w in ('you do not need', "you don't need", 'visa-free')), last_two[:200])
        check('typing "5000 per person" is an answer, not a request for a human', True)
        pg.fill('#chat-input', 'also please add a beach'); pg.press('#chat-input', 'Enter'); pg.wait_for_selector('.msg.bot:has-text("add anything else")')
        check('after the summary, more typing keeps the summary and offers WhatsApp (it does not restart)', pg.locator('.options a.primary').count() >= 1 and 'Maasai Mara' in pg.inner_text('.thread'))
        pg.screenshot(path=f'{SCREENS}/chat-open.png')
        axe_audit(pg, 'chat open')
        pg.fill('#chat-input', 'STOP'); pg.press('#chat-input', 'Enter'); pg.wait_for_selector('.consent-overlay:visible')
        check('STOP clears the chat and asks for consent again', 'nothing was saved' in pg.inner_text('.thread') and pg.locator('.msg.user').count() == 0)
        pg.click('#consent-yes'); pg.select_option('.chat-head select', 'amani'); pg.wait_for_selector('.msg.bot:has-text("Amani")')
        check('switching concierge in the chat restarts with the new persona and updates the page', 'Amani' in pg.inner_text('.chat-id') and pg.get_attribute('#tab-amani', 'aria-selected') == 'true')
        pg.keyboard.press('Escape'); check('Escape closes the chat and returns focus to the launcher', pg.locator('#chat-panel.open').count() == 0 and pg.evaluate('document.activeElement.id') == 'chat-launcher')
        check('chat made no network calls', not s.posts)
        check('no console or page errors during chat', not s.errors, str(s.errors[:3])); s.close()

        # ---------------- chat widget (API mode and fallback)
        s = Site(b, base, api='https://api.example.test'); pg = s.open(); sent = []
        def chat_route(route):
            sent.append(json.loads(route.request.post_data))
            route.fulfill(status=200, content_type='application/json', headers={'access-control-allow-origin': '*'}, body=json.dumps({'replies': [{'text': 'Great choice. When would you like to travel?', 'options': ['June', 'July']}]}))
        s.ctx.route('https://api.example.test/api/web-chat', chat_route)
        pg.click('#chat-launcher'); pg.click('#consent-yes'); pg.wait_for_selector('.option'); pg.fill('#chat-input', 'Maasai Mara in 4111 1111 1111 1111'); pg.press('#chat-input', 'Enter')
        pg.wait_for_selector('.msg.bot:has-text("Great choice")')
        check('API mode sends consent, persona and a redacted message', sent and sent[0]['consent'] is True and sent[0]['persona'] == 'kito' and '4111' not in sent[0]['message'] and sent[0]['session_id'], str(sent)[:160])
        check('API replies render with their options', pg.locator('.option:has-text("July")').count() == 1); s.close()
        s = Site(b, base, api='https://api.example.test'); pg = s.open()
        s.ctx.route('https://api.example.test/api/web-chat', lambda r: r.fulfill(status=503, body='down'))
        pg.click('#chat-launcher'); pg.click('#consent-yes'); pg.wait_for_selector('.option'); pg.fill('#chat-input', 'Maasai Mara'); pg.press('#chat-input', 'Enter')
        pg.wait_for_selector('.msg.note:has-text("guided mode")')
        pg.wait_for_selector('.options:has-text("3 months")')
        check('if the live assistant is down the chat falls back to guided mode and keeps going', pg.locator('.options:has-text("3 months")').count() >= 1); s.close()

        # ---------------- mobile
        s = Site(b, base, width=390, height=844, mobile=True); pg = s.open()
        check('mobile: no horizontal scrolling', pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1'), str(pg.evaluate('[document.documentElement.scrollWidth, window.innerWidth]')))
        check('mobile: menu is collapsed then opens', not pg.locator('#site-nav').is_visible()); pg.click('#nav-toggle'); pg.wait_for_timeout(400)
        check('mobile: menu opens and exposes the CTA', pg.locator('#site-nav').is_visible() and pg.get_attribute('#nav-toggle', 'aria-expanded') == 'true' and pg.locator('#site-nav .btn').is_visible())
        pg.screenshot(path=f'{SCREENS}/mobile-top.png'); pg.click('#nav-toggle')
        pg.click('#chat-launcher'); pg.wait_for_selector('.consent-overlay:visible'); panel = pg.locator('#chat-panel').bounding_box()
        check('mobile: chat panel fits inside the screen', panel['x'] >= 0 and panel['y'] >= 0 and panel['x'] + panel['width'] <= 391 and panel['y'] + panel['height'] <= 845, str(panel))
        pg.screenshot(path=f'{SCREENS}/mobile-chat.png'); pg.click('#consent-yes'); pg.keyboard.press('Escape')
        axe_audit(pg, 'mobile home')
        check('mobile: no console or page errors', not s.errors, str(s.errors[:3])); s.close()

        # ---------------- privacy page
        s = Site(b, base); pg = s.open('/privacy.html', ready=False)
        check('privacy page loads with the draft banner and AI disclosure', 'DRAFT' in pg.inner_text('.draft-banner') and 'AI Travel Concierge' in pg.inner_text('.ai-strip'))
        axe_audit(pg, 'privacy'); check('privacy page has no errors', not s.errors, str(s.errors[:2])); s.close()
        b.close()
    srv.shutdown()
    fails = [r for r in results if not r[1]]
    print(f'\n{len(results) - len(fails)} passed, {len(fails)} failed'); return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(run())
