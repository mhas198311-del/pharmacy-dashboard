"""Filing (الفهرسة): every supplier paper (credit invoice, preliminary return,
receipt) waits here until it is put in the supplier's fixed file/page."""
import re
from datetime import date
from . import db
from .models import SupplierPage, Receipt, FiledDoc, Setting
from .galaxy import _rows, _no, _num, _name, CREDIT


def start_date():
    s = db.session.get(Setting, "filing_start")
    try:
        return date.fromisoformat(s.value) if s else date(2026, 12, 1)
    except ValueError:
        return date(2026, 12, 1)


def _page_key(page):
    try:
        f, p = page.split("/")
        return (0, int(f), int(p))
    except (ValueError, AttributeError):
        return (1, 0, 0)


def papers(done=False):
    """[{file, suppliers: [{no, name, page, docs: [...]}]}] grouped by file."""
    place_new()
    since = start_date().isoformat()
    filed = {(f.kind, f.key) for f in FiledDoc.query.all()}
    names = {_no(d): _name(d) for d in _rows("MEDICINE_AGENT")}
    pages = {p.agent_no: p.page for p in SupplierPage.query.all()}
    docs = []
    for d in _rows("PURCHASE_INVOICE"):
        dt = str(d.get("INVOICE_DATE") or "")
        if dt >= since and str(d.get("PAYMENT_TYPE")) == CREDIT:
            key = "%s|%s|%s" % (_no(d), d.get("INVOICE_NO"), dt)
            docs.append(("inv", key, _no(d), "فاتورة", str(d.get("INVOICE_NO") or ""),
                         dt, _num(d.get("TOTAL_INVOICE"))))
    for d in _rows("RETURN_DEBIT_VOUCHER_TIT"):
        dt = str(d.get("RETURN_DATE") or "")
        if dt >= since:
            key = "%s|%s|%s" % (_no(d), dt, d.get("SERIAL_NO"))
            kind = "مرتجع أولي" if str(d.get("RETURN_FLAG")) == "0" else "مرتجع (صار رسمي)"
            docs.append(("ret", key, _no(d), kind, str(d.get("RETURN_VOU_NO") or d.get("SERIAL_NO") or ""),
                         dt, _num(d.get("TOTAL_VOUCHER"))))
    for r in Receipt.query.all():
        docs.append(("rcpt", str(r.id), r.agent_no, "وصل قبض · " + (r.method or ""),
                     r.number or "", r.date.isoformat(), r.amount))
    sup = {}
    for kind, key, no, label, num, dt, amt in docs:
        if ((kind, key) in filed) != done:
            continue
        sup.setdefault(no, []).append({"kind": kind, "key": key, "label": label,
                                       "number": num, "date": dt, "amount": amt})
    files = {}
    for no, ds in sup.items():
        page = pages.get(no, "")
        f = page.split("/")[0] if "/" in page else "بدون رقم"
        ds.sort(key=lambda x: x["date"])
        files.setdefault(f, []).append({"no": no, "name": names.get(no) or no,
                                        "page": page, "docs": ds})
    out = []
    for f, ss in files.items():
        ss.sort(key=lambda s: _page_key(s["page"]))
        out.append({"file": f, "suppliers": ss, "count": sum(len(s["docs"]) for s in ss)})
    out.sort(key=lambda g: (g["file"] == "بدون رقم", _page_key(g["file"] + "/0")))
    return out


def _setting(key, default=0):
    s = db.session.get(Setting, key)
    try:
        return int(s.value) if s else default
    except ValueError:
        return default


def layout():
    """(number of files, pages per file) from settings; (0, 0) = not set."""
    return _setting("filing_files"), _setting("filing_pages")


def _active_suppliers():
    """Suppliers with a credit invoice in the last 12 months (they have papers)."""
    since = date(date.today().year - 1, date.today().month, 1).isoformat()
    names = {_no(d): _name(d) for d in _rows("MEDICINE_AGENT")}
    act = {_no(d) for d in _rows("PURCHASE_INVOICE")
           if str(d.get("INVOICE_DATE") or "") >= since and str(d.get("PAYMENT_TYPE")) == CREDIT}
    return names, sorted((n for n in act if n in names), key=lambda n: (names[n] or n).strip())


def auto_number(files, per):
    """Number every active supplier alphabetically: file 1 pages 1..per, then
    file 2 ... Replaces all pages. Returns (numbered, left over)."""
    db.session.merge(Setting(key="filing_files", value=str(files)))
    db.session.merge(Setting(key="filing_pages", value=str(per)))
    _names, sups = _active_suppliers()
    SupplierPage.query.delete()
    n = 0
    for i, no in enumerate(sups):
        if i >= files * per:
            break
        db.session.add(SupplierPage(agent_no=no, page="%d/%d" % (i // per + 1, i % per + 1)))
        n += 1
    db.session.commit()
    return n, len(sups) - n


def place_new():
    """A new active supplier gets the next free page after the last one used
    (existing pages never move)."""
    files, per = layout()
    if not files or not per:
        return
    pages = {p.agent_no: p.page for p in SupplierPage.query.all()}
    _names, sups = _active_suppliers()
    new = [no for no in sups if no not in pages]
    if not new:
        return
    used = [_page_key(p) for p in pages.values() if _page_key(p)[0] == 0]
    i = max(((f - 1) * per + pg for _z, f, pg in used), default=0)
    for no in new:
        if i >= files * per:
            break
        db.session.add(SupplierPage(agent_no=no, page="%d/%d" % (i // per + 1, i % per + 1)))
        i += 1
    db.session.commit()


def set_pages(text):
    """Lines of 'supplier number or name <tab or comma> file/page' (pasted
    from Excel). Returns (saved, not_found)."""
    agents = {_no(d): _name(d) for d in _rows("MEDICINE_AGENT")}
    by_name = {v.strip(): k for k, v in agents.items()}
    saved, missing = 0, []
    for line in text.splitlines():
        parts = [p.strip() for p in line.replace("\t", ",").split(",") if p.strip()]
        if len(parts) < 2:
            continue
        # "name, 1/3" or Excel columns "1 | / | 3 | name" (file, slash, page, name)
        words = [p for p in parts if not re.fullmatch(r"[\d/ ]+", p)]
        digits = re.findall(r"\d+", " ".join(p for p in parts if p not in words))
        if len(digits) == 2 and words:
            who, page = words[0], "%s/%s" % (digits[0], digits[1])
        elif len(parts) >= 2 and len(parts[-1]) <= 20:
            who, page = parts[0], parts[-1]
        else:
            missing.append(line.strip()[:30])
            continue
        no = who if who in agents else by_name.get(who)
        if not no:
            missing.append(who)
            continue
        db.session.merge(SupplierPage(agent_no=no, page=page))
        saved += 1
    db.session.commit()
    return saved, missing
