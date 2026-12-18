"""Warehouse price lists (PDF) -> rows: code, name, expiry, bonus, discount, price.
Parser rules come from the old Subagents tools (step2_pricelists.py / القواعد.md)."""
# flake8: noqa  (ported as-is; kept compact)
import re, unicodedata, statistics, os

WAREHOUSES = ['الخليل', 'ترقوميا', 'ألوان قوس قزح', 'ابن خلدون', 'الجنوب', 'الحوت', 'الساري',
              'الشرايعة', 'القيمة', 'وسم']
PRIORITY = {'الخليل', 'ترقوميا'}
# what the phone shows for a warehouse's item; mohamad picks them per warehouse on the PC lists screen
FIELDS = [("wname", "اسمه عند المستودع"), ("code", "كود المستودع"), ("exp", "الانتهاء"), ("bonus", "البونص (كل العروض)"),
          ("disc", "الخصم"), ("tax", "الضريبة"), ("price", "السعر"), ("unit", "الصافي للعلبة"), ("line", "سطر الملف كامل")]
SHOW_DEFAULT = "bonus,disc,exp,unit"


def layout_text(data):
    """pdftotext -layout look-alike from PyMuPDF word boxes (no poppler on Render)."""
    import pymupdf as fitz
    out=[]
    with fitz.open(stream=data, filetype="pdf") as doc:
        for page in doc:
            words=page.get_text("words")   # x0,y0,x1,y1,word,block,line,wno
            if not words: out.append('\f'); continue
            cws=[(w[2]-w[0])/max(1,len(w[4])) for w in words if len(w[4])>2]
            cw=statistics.median(cws) if cws else 5
            hs=[w[3]-w[1] for w in words]; tol=statistics.median(hs)*0.55
            rows=[]
            for w in sorted(words,key=lambda w:(w[1]+w[3])/2):
                c=(w[1]+w[3])/2
                if rows and abs(c-rows[-1][0])<=tol: rows[-1][1].append(w)
                else: rows.append([c,[w]])
            for _c,ws in rows:
                line=''
                for w in sorted(ws,key=lambda w:w[0]):
                    col=int(w[0]/cw)
                    if len(line)<col: line+=' '*(col-len(line))
                    elif line and not line.endswith(' '): line+=' '
                    line+=w[4]
                out.append(line)
            out.append('\f')
    return '\n'.join(out)

NAMES=[('ابن خلدون','ابن خلدون'),('الجنوب','الجنوب'),('ترقوميا','ترقوميا'),('قوس قزح','ألوان قوس قزح'),('الساري','الساري'),
       ('القيمة','القيمة'),('الشرايعة','الشرايعة'),('الحوت','الحوت'),('وسم','وسم'),('الخليل','الخليل')]
def whname(fn, text):
    """Warehouse name from the file name, otherwise from the header text (file names change every month)."""
    for k,v in NAMES:
        if k in fn: return v
    head=text[:3000]; flat=head.replace(' ','')
    hits=sorted((min([p for p in (head.find(k),flat.find(k.replace(' ',''))) if p>=0] or [99999]),v) for k,v in NAMES)
    if hits[0][0]<99999: return hits[0][1]
    if 'Hot Items' in head: return 'الحوت'
    return fn
DATE=re.compile(r'(\d{2}/\d{2}/\d{2,4}|\d{2}/\d{4}|\d{2}-\d{2}-\s*\n?\s*\d{4})')
PRICE=re.compile(r'(?<![\d/])(\d*\.\d{3})(?!\d)')
BON=re.compile(r'(\d{1,3})\s*[/+]\s*(\d{1,3})(?![\d/])')
PCT=re.compile(r'(\d{1,3})\s*%')
def parse_text(raw, fn="", wh=None):
    """Rows of one warehouse price list from its layout text (ported from the
    old Subagents step2_pricelists.py; rules in its القواعد.md)."""
    text=unicodedata.normalize('NFKC',raw)
    wh=wh or whname(fn,text)
    lines=text.splitlines()
    hoot = wh=='الحوت'
    recs=[];cur=None;hdr=None
    start=re.compile(r'^\s{0,14}(?:\d{1,4}\s+)?(\d{3,7})\s+(\S.*)$') if wh=='الشرايعة' else re.compile(r'^\s{0,14}(\d{3,7})\s{1,12}(\S.*)$')
    for ln in lines:
        if re.search(r'\b(Code|CODE)\b',ln) and re.search(r'Price|PRICE',ln): hdr=ln; continue
        if hoot:
            m=re.search(r'^\s*\d{1,2}%\s+(\d*\.\d{3})\s+(\d{2}-\d{2})-\s+(.*?)\s(\d{5,7})\s*$',ln)
            if m:
                if cur: recs.append(cur)
                cur={'code':m.group(4),'body':m.group(3),'price':m.group(1),'exp':m.group(2),'cont':[],'line':ln}
                continue
            if cur and re.search(r'\b(20\d\d)\b',ln) and not cur.get('yr'):
                cur['yr']=re.search(r'\b(20\d\d)\b',ln).group(1); continue
            continue
        m=start.match(ln)
        if m and not DATE.fullmatch(m.group(1)):
            if cur: recs.append(cur)
            cur={'code':m.group(1),'body':m.group(2),'cont':[],'hdr':hdr,'line':ln}
        elif cur is not None and ln.strip() and len(cur['cont'])<3 and not re.search(r'PAGE|Page No|Code|CODE',ln):
            cur['cont'].append(ln)
    if cur: recs.append(cur)
    out=[]
    for r in recs:
        if hoot:
            body=r['body']
            m=re.search(r'(\d+)%\s+(\d+)%\s+(\d+)%\s+(.*)$',body)
            disc=0; name=body
            if m: disc=min(int(m.group(1)),int(m.group(2)),int(m.group(3))); name=m.group(4)   # lowest = credit; higher tiers are for cash
            exp=r['exp']+'-'+r.get('yr','')
            cash='كاش' in name.replace(' ','')
            name=re.sub(r'\(\s*ك\s*ا\s*ش\s*\)','',name).replace('*','').strip()
            tx=re.match(r'\s*(\d{1,2})%',r['line']) if r.get('line') else None
            out.append(dict(wh=wh,code=r['code'],name=name,exp=norm_exp(exp),bonus=[],disc=disc,price=float(r['price']),cash=cash,
                            tax=int(tx.group(1)) if tx else None,line=' '.join(r['line'].split()) if r.get('line') else None)); continue
        full=r['body']+' \n '+' \n '.join(r['cont'])
        dm=DATE.search(full)
        name=r['body']
        if dm and dm.start()<len(r['body']): name=r['body'][:dm.start()]
        tx=re.search(r'\s+(\d{1,2})\s*%\s*$',name)    # tax col before date
        tax=int(tx.group(1)) if tx else None
        name=re.sub(r'\s+\d{1,2}\s*%\s*$','',name)
        name=name.strip().lstrip('*').strip()          # the whole name up to the date (16-12: the PDF reader
                                                       # spaces words widely, so cutting at a double space lost words)
        after=full[dm.end():] if dm else full
        prices=PRICE.findall(after) or PRICE.findall(full)
        price=float(prices[-1]) if prices else None
        seg=after if wh=='الجنوب' else (after.split(prices[-1])[0] if prices else after)
        bon=[(int(a),int(b)) for a,b in BON.findall(seg) if int(a)>0]
        if wh=='ابن خلدون':
            seg2=re.split(r'\d{1,3}\s*%|\d*\.\d{3}',after)[0]
            nums=[int(x) for x in re.findall(r'(?<![\w.])\d{1,3}(?![\w.%])',seg2.replace('+',' '))]
            bon=[(nums[i],nums[i+1]) for i in range(0,len(nums)-1,2) if nums[i]>0]
        pct=[int(x) for x in PCT.findall(after)]
        disc=0
        if wh=='ابن خلدون':
            # CR% vs CA%: use column position in the header
            h=r['hdr'] or ''
            cr=h.find('CR%'); ca=h.find('CA%')
            src=[r['line']]+r['cont']
            for l in src:
                for m in re.finditer(r'(\d{1,3})%',l):
                    pos=m.end()
                    if DATE.search(l) and pos<DATE.search(l).start(): continue  # tax
                    if cr>0 and ca>0 and abs(pos-cr-2)<=abs(pos-ca-2): disc=max(disc,int(m.group(1)))
        elif wh=='الساري':
            disc=0                    # its "B. DISC%" is the bonus as a percent (3/2 = 60%), not a discount
            tax=pct[-1] if pct else tax
        else:
            disc=max(pct or [0])
        cash='كاش' in full.replace(' ','') or 'cash' in full.lower()
        out.append(dict(wh=wh,code=r['code'],name=' '.join(name.split()),exp=norm_exp(dm.group(1) if dm else ''),bonus=bon,disc=disc,price=price,cash=cash,
                        tax=tax,line=' '.join((r.get('line') or r['body']).split())))
    out=[x for x in out if x['price'] and re.search(r'[A-Za-z\u0600-\u06ff]',x['name'])]
    return wh,out
def norm_exp(s):
    s=re.sub(r'\s','',s)
    m=re.match(r'(\d{2})/(\d{2})/(\d{2,4})$',s)
    if m: y=m.group(3); y='20'+y if len(y)==2 else y; return f'{y}-{m.group(2)}'
    m=re.match(r'(\d{2})/(\d{4})$',s)
    if m: return f'{m.group(2)}-{m.group(1)}'
    m=re.match(r'(\d{2})-(\d{2})-(\d{4})$',s)
    if m: return f'{m.group(3)}-{m.group(2)}'
    return ''


def unit_price(r):
    """Net price per box: discount d% = like 100+d free; bonus a+b = price*a/(a+b) (best tier)."""
    p = r.get("price") or 0
    best = p * 100 / (100 + (r.get("disc") or 0))
    for a, b in r.get("bonus") or []:
        best = min(best, p * a / (a + b))
    return round(best, 3)


def split_cells(line):
    return [c.strip() for c in re.split(r"\s{2,}", line.strip()) if c.strip()]


def sample_lines(raw, n=8):
    """Lines that look like item rows (several cells, a number in them)."""
    out = []
    for ln in unicodedata.normalize('NFKC', raw).splitlines():
        cells = split_cells(ln)
        if len(cells) >= 3 and any(re.search(r"\d", c) for c in cells) and re.search(r"[A-Za-z\u0600-\u06ff]", ln):
            out.append(cells)
            if len(out) >= n:
                break
    return out


CUT_FIELDS = [("code", "الكود", "#FFD54F"), ("name", "الاسم", "#81D4FA"), ("exp", "الانتهاء", "#CE93D8"),
              ("bonus", "البونص", "#A5D6A7"), ("bonus2", "بونص 2", "#C5E1A5"), ("bonus3", "بونص 3", "#DCEDC8"),
              ("disc", "الخصم", "#FFAB91"), ("tax", "الضريبة", "#B0BEC5"),
              ("price", "السعر", "#F48FB1")]


def _cut(ln, a, b):
    """Text between two positions; a word the limit cuts through belongs to this column."""
    b = min(len(ln), b)
    if a >= b:
        return ""
    while a > 0 and ln[a - 1] != ' ' and ln[a] != ' ':
        a -= 1
    while b < len(ln) and ln[b - 1] != ' ' and ln[b] != ' ':
        b += 1
    return ln[a:b].strip()


def _by_fields(lines, wh, cuts):
    """Rows from (field getter, whole line) pairs, by marked column limits."""
    rows, bad = [], 0
    for g, ln in lines:
        pm, name, code = PRICE.findall(g("price")), ' '.join(g("name").split()).strip('* '), g("code").strip('* ')
        if not pm or not re.search(r'[A-Za-z\u0600-\u06ff]', name):
            continue
        if "code" in cuts and not re.fullmatch(r"\d{2,8}", code):
            bad += 1
            continue
        dm, d, t = DATE.search(g("exp")), re.findall(r"\d{1,3}", g("disc")), re.findall(r"\d{1,2}", g("tax"))
        rows.append(dict(wh=wh, code=code or None, name=name, exp=norm_exp(dm.group(1)) if dm else '',
                         bonus=[(int(a), int(b)) for k in ("bonus", "bonus2", "bonus3")      # a list may have 2-3 deal columns
                                for a, b in BON.findall(g(k)) if int(a) > 0],
                         disc=int(d[0]) if d else 0, price=float(pm[-1]), tax=int(t[0]) if t else None,
                         cash='كاش' in ln.replace(' ', '') or 'cash' in ln.lower(), line=' '.join(ln.split())))
    return rows, bad


def parse_cuts(raw, wh, cuts):
    """Rows by column limits as character positions in the read text (older way)."""
    return _by_fields(((lambda k, ln=ln: _cut(ln, *cuts[k]) if k in cuts else "", ln)
                       for ln in unicodedata.normalize('NFKC', raw).splitlines()), wh, cuts)


def pdf_lines(data):
    """Word boxes of each printed line of the PDF (x0, y0, x1, y1, word, ...)."""
    import pymupdf as fitz
    with fitz.open(stream=data, filetype="pdf") as doc:
        for page in doc:
            words = page.get_text("words")
            if not words:
                continue
            hs = sorted(w[3] - w[1] for w in words)
            tol, rows = hs[len(hs) // 2] * 0.55, []
            for w in sorted(words, key=lambda w: (w[1] + w[3]) / 2):
                yc = (w[1] + w[3]) / 2
                if rows and abs(rows[-1][0] - yc) <= tol:
                    rows[-1][1].append(w)
                else:
                    rows.append([yc, [w]])
            for _y, ws in rows:
                yield [(w[0], w[2], unicodedata.normalize('NFKC', w[4])) for w in ws]


def parse_xcuts(data, wh, cuts):
    """Rows by column limits mohamad marked on the PDF page itself (x positions):
    a word belongs to the column its middle falls in."""
    def getter(ws):
        def g(k):
            if k not in cuts:
                return ""
            sel = [w for w in ws if cuts[k][0] <= (w[0] + w[1]) / 2 <= cuts[k][1]]
            ar = sum(bool(re.search(r'[\u0600-\u06ff]', w[2])) for w in sel) * 2 > len(sel)
            return ' '.join(w[2] for w in sorted(sel, key=lambda w: -w[0] if ar else w[0]))
        return g
    return _by_fields(((getter(ws), ' '.join(w[2] for w in sorted(ws))) for ws in pdf_lines(data)), wh, cuts)


def page_png(data, p=0, zoom=1.5, picture=True):
    """One page of the PDF as a picture, its width in PDF units and the page count (to mark column limits on)."""
    import pymupdf as fitz
    with fitz.open(stream=data, filetype="pdf") as doc:
        page = doc[max(0, min(p, len(doc) - 1))]
        png = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom)).tobytes("png") if picture else None
        return png, page.rect.width, len(doc)


def read(raw, fn, wh, tpl, pdf=None):
    """(rows, unreadable lines) of one file: marked column limits, old column template, or the built-in reader."""
    if tpl and "xcuts" in tpl:
        return parse_xcuts(pdf, wh, tpl["xcuts"]) if pdf else ([], 0)
    if tpl and "cuts" in tpl:
        return parse_cuts(raw, wh, tpl["cuts"])
    if tpl:
        return parse_template(raw, wh, tpl)
    return parse_text(raw, fn, wh)[1], 0


def parse_template(raw, wh, tpl):
    """Rows by a column template. Returns (rows, lines that looked like items
    but failed the checks)."""
    need = [tpl[k] for k in ("code", "name", "price") if isinstance(tpl.get(k), int)]  # bonus/disc/exp may be blank
    rows, bad = [], 0
    for ln in unicodedata.normalize('NFKC', raw).splitlines():
        cells = split_cells(ln)
        if len(cells) < 3 or not re.search(r"\d", ln):
            continue
        if need and len(cells) <= max(need):
            bad += 1
            continue
        get = lambda k: cells[tpl[k]] if isinstance(tpl.get(k), int) and tpl[k] < len(cells) else ""
        code, name = get("code"), get("name")
        try:
            price = float(get("price").replace(",", ""))
        except ValueError:
            price = None
        if (tpl.get("code") is not None and not re.fullmatch(r"\d{2,8}", code)) or not price \
                or not re.search(r"[A-Za-z\u0600-\u06ff]", name):
            bad += 1
            continue
        bon = [(int(a), int(b)) for a, b in BON.findall(get("bonus")) if int(a) > 0]
        dm = re.findall(r"\d+", get("disc"))
        cash = 'كاش' in ln.replace(' ', '') or 'cash' in ln.lower()
        rows.append(dict(wh=wh, code=code or None, name=' '.join(name.split()), exp=norm_exp(get("exp")),
                         bonus=bon, disc=int(dm[0]) if dm else 0, price=price, cash=cash, line=' '.join(ln.split())))
    return rows, bad
