"""Builds dist/lawi-single.html: the whole site in ONE file (CSS, JS and images inlined) for a quick preview or
simple hosting. The Netlify security headers do not apply to it, so prefer the folder for production.
    python tools/build_single_file.py"""
import base64, mimetypes, os, re
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def uri(path):
    mime = mimetypes.guess_type(path)[0] or 'application/octet-stream'
    return f'data:{mime};base64,' + base64.b64encode(open(os.path.join(ROOT, path), 'rb').read()).decode()
def read(p): return open(os.path.join(ROOT, p), encoding='utf-8').read()
html = read('index.html')
css = read('assets/css/styles.css')
js = {n: read(f'assets/js/{n}.js') for n in ('config', 'data', 'app')}
for rel in sorted({m for src in (html, js['data'], js['app']) for m in re.findall(r'assets/(?:img|avatars|photos)/[\w.-]+', src)}):
    if os.path.exists(os.path.join(ROOT, rel)) and not rel.endswith('hero.jpg'):
        html, js['data'], js['app'] = (s.replace(rel, uri(rel)) for s in (html, js['data'], js['app']))
html = html.replace('<link rel="stylesheet" href="assets/css/styles.css">', '<style>' + css + '</style>')
for n in ('config', 'data', 'app'):
    html = html.replace(f'<script src="assets/js/{n}.js"></script>', '<script>' + js[n] + '</script>')
html = re.sub(r'<link rel="(?:icon|apple-touch-icon)"[^>]*>\n?', '', html)
os.makedirs(os.path.join(ROOT, 'dist'), exist_ok=True)
out = os.path.join(ROOT, 'dist', 'lawi-single.html'); open(out, 'w', encoding='utf-8').write(html)
print(f'wrote {out} ({len(html) / 1024:.0f} KB)')
