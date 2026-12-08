"""Release gate: lists what must be fixed before the site goes live. Exit code 1 if there are blockers.
    python tools/check_release.py"""
import json, os, re, sys
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def load(path):
    t = open(os.path.join(ROOT, path), encoding='utf-8').read()
    return json.loads(t[t.index('=') + 1:].strip().rstrip(';'))
C, D = load('assets/js/config.js'), load('assets/js/data.js')
blockers, warnings, info = [], [], []
exists = lambda p: os.path.exists(os.path.join(ROOT, p))

num = re.sub(r'\D', '', C.get('whatsappNumber', ''))
if not (8 <= len(num) <= 15): blockers.append('config.js: "whatsappNumber" is empty or invalid. Use digits only with the country code, e.g. 254700000000. Every WhatsApp button depends on it.')
privacy = open(os.path.join(ROOT, 'privacy.html'), encoding='utf-8').read()
left = re.findall(r'\[\[[^\]]*\]\]', privacy)
if left or 'DRAFT' in privacy: blockers.append(f'privacy.html is still a draft ({len(left)} [[bracketed]] items). Fill them in, remove the DRAFT banner, and have a lawyer review it.')
for f in ('index.html', 'privacy.html'):
    h = open(os.path.join(ROOT, f), encoding='utf-8').read()
    if re.search(r'\sstyle\s*=', h): blockers.append(f'{f}: inline style attribute found. The Content-Security-Policy in netlify.toml blocks it.')
    if re.search(r'<script(?![^>]*(src=|type="application/ld\+json"))[^>]*>', h): blockers.append(f'{f}: inline <script> found. The Content-Security-Policy blocks it.')
for t in D['packages']:
    if len(t.get('plan', [])) != t['days']: blockers.append(f'data.js: package "{t["id"]}" has {len(t.get("plan", []))} plan days but days = {t["days"]}.')
    if t.get('priceTo') is not None and (t.get('priceFrom') is None or t['priceTo'] < t['priceFrom']): blockers.append(f'data.js: package "{t["id"]}" has a priceTo without a valid priceFrom.')
    if t.get('priceFrom') is not None and not t.get('verifiedOn'): blockers.append(f'data.js: package "{t["id"]}" shows a price with no "verifiedOn" date. Rates must carry a last-verified date.')
for x in D['trust'].get('partners', []):
    if x.get('verified') and not x.get('evidence'): blockers.append(f'data.js: partner badge "{x.get("label")}" is marked verified without "evidence" (licence number or registry link). Do not show badges you cannot prove.')
if C.get('apiBase'):
    host = urlparse(C['apiBase']).netloc; toml = open(os.path.join(ROOT, 'netlify.toml')).read()
    if host not in toml: blockers.append(f'netlify.toml: add https://{host} to the Content-Security-Policy connect-src, or the browser will block calls to the API.')
for p in D['personas']:
    if p['avatar'].endswith('.svg') and 'avatars/' in p['avatar']: warnings.append(f'persona {p["name"]}: still using a placeholder avatar ({p["avatar"]}). Replace with an approved portrait (label AI-generated images as AI).')
    elif not exists(p['avatar']): blockers.append(f'persona {p["name"]}: avatar file {p["avatar"]} does not exist.')
missing = [t['photo'] for t in D['packages'] if not exists(t['photo'])]
if missing: warnings.append('missing destination photos (the spec asks for real, licensed photos): ' + ', '.join(os.path.basename(m) for m in missing))
if not exists('assets/photos/hero.jpg'): warnings.append('no hero photo (assets/photos/hero.jpg): the hero uses the plain green gradient.')
drafts = [t['id'] for t in D['packages'] if t.get('draft')]
if drafts: warnings.append(f'{len(drafts)} packages are marked "draft": their inclusions are generic. Confirm each with the operator rate sheet, then set draft to false.')
unpriced = [t['id'] for t in D['packages'] if t.get('priceFrom') is None]
if unpriced: warnings.append(f'{len(unpriced)} packages have no "priceFrom": the cards show "Rate on request". Add operator-verified rates with a "verifiedOn" date.')
if not any(x.get('verified') for x in D['trust'].get('partners', [])): warnings.append('no verified partner badges: the trust bar shows only the disclaimer. Add operators (with evidence) once licences are checked.')
if not C.get('contactEmail'): warnings.append('config.js: "contactEmail" is empty (the footer shows no contact).')
if not C.get('apiBase'): info.append('apiBase is empty: the web chat runs in guided mode and the form hands off to WhatsApp. Nothing is stored on this site.')
info.append('The logo reads "TRAVEL & SAFARIS" but the page text says "VACATIONS & SAFARIS" (as in the spec). Pick one brand name and update config.js and the logo to match.')
info.append('The logo file came from an AI image tool: check its terms for commercial use and keep a vector or original copy.')

for title, items in (('BLOCKERS (fix before launch)', blockers), ('WARNINGS (content to finish)', warnings), ('NOTES', info)):
    print(f'\n{title}: {len(items)}')
    for i in items: print('  -', i)
print('\nRESULT:', 'NOT READY' if blockers else 'no blockers' + (' (warnings remain)' if warnings else ''))
sys.exit(1 if blockers else 0)
