"""Turns page.html into the static site in ../site, which Vercel serves.

python3 build.py                                      preview, no download link yet
python3 build.py --url https://... --download https://...   for launch
"""
import argparse, json, pathlib, re, shutil
a = argparse.ArgumentParser()
a.add_argument('--url', default='', help='public address of the site, for link previews')
a.add_argument('--download', default='', help='https address of the setup file')
o = a.parse_args()
if o.download and not o.download.startswith('https://'):
    raise SystemExit('Use an https link to the setup file.')
here = pathlib.Path(__file__).resolve().parent
out = here.parent / 'site'
s = (here / 'page.html').read_text()
css = re.search(r'<style>\n(.*?)</style>', s, re.S)[1]
body = re.search(r'</helmet>\n(.*)</x-dc>', s, re.S)[1]
js = re.search(r'lines: \[(.*?)\n      \]', s, re.S)[1]
lines = re.findall(r"\['(.*?)', '(.*?)'\]", js)
assert len(lines) == 10

def sub(old, new, n=1):
    global body
    assert body.count(old) == n, (old, body.count(old))
    body = body.replace(old, new)

m = re.search(r'<sc-for[^>]*>\n(.*?)</sc-for>\n', body, re.S)
body = body.replace(m[0], ''.join(m[1].replace('{{ l.say }}', x).replace('{{ l.does }}', y) for x, y in lines))
sub('aria-label="{{ muteLabel }}" onClick="{{ toggle }}"', 'id="shark" aria-label="Mute the shark"')
sub('{{ heroFace }}', '/img/listening.webp')
m = re.search(r'<img src="\{\{ lockSrc \}\}" alt="([^"]*)" (style="[^"]*")>', body)
body = body.replace(m[0], f'<video id="lock-video" muted loop playsinline preload="none" poster="/img/lock-in.webp" aria-label="{m[1]}" {m[2]}></video>')
sub('onClick="{{ playLock }}"', 'id="lock"')
sub('{{ lockLabel }}', 'Play the animation')
sub('<p style="margin: 14px 0 0; font-size: 15px; color: #ddd0f5">[SETUP FILE LINK GOES HERE]</p>\n', '')
if not o.download:  # no public setup file yet
    sub('padding: 12px 22px">Download</a>', 'padding: 12px 22px">Coming soon</a>')
    sub('font-size: 20px; padding: 17px 30px; white-space: nowrap">Download for Windows</a>', 'font-size: 20px; padding: 17px 30px; white-space: nowrap">Coming soon for Windows</a>')
    sub('<a href="#get" class="btn" style="display: inline-block; background: #9b66ff; color: #07040d; text-decoration: none; font-weight: 700; font-size: 20px; padding: 17px 30px">Download for Windows</a>',
        '<p style="display: inline-block; margin: 0; border: 3px solid #9b66ff; color: #c39cff; font-weight: 700; font-size: 20px; padding: 14px 27px">Coming soon</p>')
else:
    sub('<a href="#get" class="btn" style="display: inline-block; background: #9b66ff', '<a href="/download" class="btn" style="display: inline-block; background: #9b66ff')
body = re.sub(r'@@(\w+)', r'/img/\1.webp', body)
assert '{{' not in body and '@@' not in body and 'sc-' not in body
desc = 'Emerus is a voice assistant for Windows. Say “Hey Emerus”, then ask for a reminder, a song, a WhatsApp message or an hour of peace.'
social = ''
if o.url:
    u = o.url.rstrip('/')
    social = f'<link rel="canonical" href="{u}/">\n<meta property="og:url" content="{u}/">\n<meta property="og:image" content="{u}/img/share.png">\n<meta name="twitter:card" content="summary">\n'
html = f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Emerus, a voice assistant for Windows</title>
<meta name="description" content="{desc}">
<meta name="theme-color" content="#9b66ff">
<meta property="og:type" content="website">
<meta property="og:title" content="Hey Emerus">
<meta property="og:description" content="{desc}">
{social}<link rel="icon" type="image/png" href="/img/icon.png">
<link rel="preload" href="/fonts/jersey-10-latin-400-normal.woff2" as="font" type="font/woff2" crossorigin>
<style>
@font-face{{font-family:Inter;src:url(/fonts/inter-latin-wght-normal.woff2) format("woff2");font-weight:100 900;font-display:swap}}
@font-face{{font-family:"Jersey 10";src:url(/fonts/jersey-10-latin-400-normal.woff2) format("woff2");font-display:swap}}
{css}</style>
</head>
<body>
{body}<script src="/main.js"></script>
</body>
</html>
'''
if out.exists():
    shutil.rmtree(out)
out.mkdir()
(out / 'index.html').write_text(html)
shutil.copy(here / 'main.js', out)
for d in ('img', 'fonts'):
    shutil.copytree(here / d, out / d)
csp = "default-src 'none'; img-src 'self' data:; media-src 'self'; font-src 'self'; style-src 'unsafe-inline'; script-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
cfg = {'$schema': 'https://openapi.vercel.sh/vercel.json', 'headers': [
    {'source': '/(.*)', 'headers': [
        {'key': 'Content-Security-Policy', 'value': csp},
        {'key': 'X-Content-Type-Options', 'value': 'nosniff'},
        {'key': 'Referrer-Policy', 'value': 'no-referrer'}]},
    {'source': '/fonts/(.*)', 'headers': [{'key': 'Cache-Control', 'value': 'public, max-age=31536000, immutable'}]}]}
cfg['redirects'] = []
if o.url:  # the project's spare addresses all forward to the chosen one
    cfg['redirects'] += [{'source': p, 'has': [{'type': 'host', 'value': h}], 'destination': o.url.rstrip('/') + p, 'permanent': False}
                         for h in ('emerusai.vercel.app', 'emerus-app.vercel.app', 'emerus-lemon.vercel.app')
                         for p in ('/', '/:path+')]
if o.download:
    cfg['redirects'] += [{'source': '/download', 'destination': o.download, 'permanent': False}]
(out / 'vercel.json').write_text(json.dumps(cfg, indent=2) + '\n')
print('Built', out, '| download link:', o.download or 'NOT SET', '| address:', o.url or 'NOT SET')
