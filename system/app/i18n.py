"""English version of every screen, picked by the device language.

Screens are written in Arabic. When the browser's preferred language is
English, the finished HTML page is translated with i18n_en.json (Arabic ->
English) and flipped to left-to-right. Data (supplier and item names, form
values) is left as it is. The cheque print page always stays Arabic.
"""
import json
import os
import re

from flask import request

_D = json.load(open(os.path.join(os.path.dirname(__file__), "i18n_en.json"), encoding="utf-8"))
for _k in [k for k in _D if '"' in k or "'" in k]:      # the same text as it shows in the page
    _D[_k.replace('"', "&#34;").replace("'", "&#39;")] = _D[_k].replace('"', "&#34;").replace("'", "&#39;")
    _D[_k.replace('"', "&quot;")] = _D[_k].replace('"', "&quot;")
L = "ء-ْ"                      # Arabic letters + marks
SKIP = ("/cheques/print",)               # cheques are printed in Arabic
_SPEC = re.compile(r"%(?:\\\.\d+)?[sdgf]")

# keys with %s/%d...: one regex each, values captured and put back in order
_FMT = []
for k, v in _D.items():
    if "%" in k and _SPEC.search(re.escape(k)):
        p = _SPEC.sub(lambda m: r"([^<\n]{1,80}?)" if m.group(0)[-1] == "s" else r"(-?[\d.,]+)", re.escape(k))
        n = iter(range(1, 20))
        _FMT.append((re.compile(rf"(?<![{L}]){p}(?![{L}])"),
                     re.sub(r"%(?:\.\d+)?[sdgf]", lambda m: rf"\g<{next(n)}>", v.replace("\\", r"\\"))))


def _alt(k):
    e = re.escape(k)
    if " " in k.strip():                 # a phrase: translate it anywhere
        return e
    # one word: only when it stands alone, so names like "مستودع الشفاء" stay whole
    return rf"(?<![{L}] ){e}(?! [{L}])"


_KEYS = sorted((k for k in _D if "%" not in k), key=len, reverse=True)
# a key ending in "ـ" (بـ / لـ) is joined to the next word, so no check after it
_RX = re.compile(rf"(?<![{L}])(?:{'|'.join(_alt(k) + ('' if k.endswith('ـ') else rf'(?![{L}])') for k in _KEYS)})")


def tr(s):
    """Translate Arabic UI text inside a piece of text or script."""
    if not re.search(f"[{L}]", s):
        return s
    for rx, rep in _FMT:
        s = rx.sub(rep, s)
    s = _RX.sub(lambda m: _D[m.group(0)], s)
    return s.replace("، ", ", ").replace("؟", "?")


def _css(s):
    s = re.sub(r"\b(text-align|float)(\s*:\s*)(left|right)",
               lambda m: m.group(1) + m.group(2) + ("left" if m.group(3) == "right" else "right"), s)
    s = re.sub(r"\b(margin|padding|border)-(left|right)\b",
               lambda m: m.group(1) + "-" + ("left" if m.group(2) == "right" else "right"), s)
    s = re.sub(r"(?<![-\w.])(left|right)(\s*:)",
               lambda m: ("left" if m.group(1) == "right" else "right") + m.group(2), s)
    return s.replace("direction:rtl", "direction:ltr").replace("direction: rtl", "direction: ltr")


_ATTR = re.compile(r'\b(placeholder|title|aria-label|alt|onclick|onsubmit|onchange|style|data-confirm)="([^"]*)"')


def _tag(t):
    t = t.replace('dir="rtl"', 'dir="ltr"').replace('lang="ar"', 'lang="en"')
    t = _ATTR.sub(lambda m: f'{m.group(1)}="{_css(m.group(2)) if m.group(1) == "style" else tr(m.group(2))}"', t)
    if re.match(r'<input[^>]*type="(submit|button)"', t):
        t = re.sub(r'\bvalue="([^"]*)"', lambda m: f'value="{tr(m.group(1))}"', t)
    return t


_PARTS = re.compile(r"(<script\b[^>]*>.*?</script>|<style\b[^>]*>.*?</style>|<!--.*?-->|<[^>]+>)", re.S)


_FLIP = str.maketrans("←→", "→←")      # arrows point the other way in English (‹ › mirror by themselves)
_NAME = re.compile(rf"[{L}][{L}\s./-]*[{L}]|[{L}]")


def page(html):
    # an <option> without value sends its text: keep the Arabic text as its value
    html = re.sub(r"<option((?:(?!value=)[^>])*)>([^<]*)</option>",
                  r'<option value="\2"\1>\2</option>', html)
    out, last = [], ""
    for i, p in enumerate(_PARTS.split(html)):
        if i % 2 == 0:
            p = tr(p).translate(_FLIP)
            if not re.match(r"<(option|textarea|title)\b", last):   # Arabic names keep their own order
                p = _NAME.sub(r"<bdi>\g<0></bdi>", p)
            out.append(p)
            continue
        last = p
        if p.startswith("<script"):
            out.append(tr(p))
        elif p.startswith("<style"):
            out.append(_css(p))
        elif p.startswith("<!--"):
            out.append(p)
        else:
            out.append(_tag(p))
    return "".join(out)


def lang():
    q = request.args.get("lang") or request.cookies.get("lang")
    if q in ("ar", "en"):
        return q
    return request.accept_languages.best_match(["ar", "en"]) or "ar"


def init(app):
    @app.after_request
    def _english(resp):
        if request.args.get("lang") in ("ar", "en"):
            resp.set_cookie("lang", request.args["lang"], max_age=365 * 86400)
        resp.vary.add("Accept-Language")
        if (resp.mimetype == "text/html" and not resp.direct_passthrough
                and lang() == "en" and not request.path.startswith(SKIP)):
            resp.set_data(page(resp.get_data(as_text=True)))
        return resp
