"""Pack index.html, the 3D library and the fonts into one file that runs without internet.
Usage: python3 build-offline.py <three.min.js> <barlow-condensed-600.woff2> <barlow-condensed-700-italic.woff2>"""
import base64, re, sys, pathlib
here = pathlib.Path(__file__).parent
three, regular, italic = (pathlib.Path(p).read_bytes() for p in sys.argv[1:4])
page = (here / 'index.html').read_text()
face = lambda w, st, d: f"@font-face{{font-family:'Barlow Condensed';font-weight:{w};font-style:{st};src:url(data:font/woff2;base64,{base64.b64encode(d).decode()}) format('woff2')}}"
lib = three.decode().replace('</script', '<\\/script')
for pattern, new in [(r'<link rel="stylesheet"[^>]*>', '<style>' + face(600, 'normal', regular) + face(700, 'italic', italic) + '</style>'),
                     (r'<script src="https://cdn[^"]*"></script>', '<script>' + lib + '</script>')]:
    page, n = re.subn(pattern, lambda m: new, page)
    assert n == 1, pattern
(here / 'volcano-island-offline.html').write_text(page)
