"""Pack index.html, the 3D library and the fonts into one file that runs without internet.
Usage: python3 build-offline.py <three.min.js> <lilita.woff2> <nunito.woff2>"""
import base64, re, sys, pathlib
here = pathlib.Path(__file__).parent
three, lilita, nunito = (pathlib.Path(p).read_bytes() for p in sys.argv[1:4])
page = (here / 'index.html').read_text()
face = lambda n, w, d: f"@font-face{{font-family:'{n}';font-weight:{w};src:url(data:font/woff2;base64,{base64.b64encode(d).decode()}) format('woff2')}}"
lib = three.decode().replace('</script', '<\\/script')
for pattern, new in [(r'<link rel="stylesheet"[^>]*>', '<style>' + face('Lilita One', 400, lilita) + face('Nunito', 800, nunito) + '</style>'),
                     (r'<script src="https://cdn[^"]*"></script>', '<script>' + lib + '</script>')]:
    page, n = re.subn(pattern, lambda m: new, page)
    assert n == 1, pattern
(here / 'volcano-island-offline.html').write_text(page)
