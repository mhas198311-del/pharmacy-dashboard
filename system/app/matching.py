"""Warehouse lists <-> our items: upload, links, suggestions and per-item offers.
Rules (old Subagents القواعد.md): links are saved forever (by warehouse code);
a confirmed link beats a suggestion; different strength (mg) is rejected,
different pack size goes to review; cash-only rows are left out."""
import csv
import os
from datetime import date, datetime
from . import db
from .models import MatchLink, PriceList, PriceRow, SyncLog
from . import pricelists, whmatch


def import_reference():
    """One-time import of the approved Subagents reference (مرجع المستودعات)."""
    if MatchLink.query.filter(MatchLink.code.isnot(None)).first():
        return
    path = os.path.join(os.path.dirname(__file__), "data", "wh_links.csv")
    seen = {(m.supplier, m.raw_name) for m in MatchLink.query.all()}
    for r in csv.DictReader(open(path, encoding="utf-8")):
        k = (r["wh"], r["wh_name"])
        if k in seen or not r["wh_name"]:
            continue
        seen.add(k)
        db.session.add(MatchLink(supplier=r["wh"], raw_name=r["wh_name"], code=r["code"] or None,
                                 medicine_no=str(r["medicine_no"]),
                                 status="linked" if r["status"] == "معتمد" else "rejected",
                                 by="مرجع المستودعات"))
    db.session.commit()


def warehouses(active_only=True):
    """Warehouse rows; the ten built-in ones are created on first use."""
    from .models import Warehouse
    have = {w.name: w for w in Warehouse.query.all()}
    for n in pricelists.WAREHOUSES:
        if n not in have:
            have[n] = Warehouse(name=n, active=True)
            db.session.add(have[n])
    db.session.commit()
    order = {n: i for i, n in enumerate(pricelists.WAREHOUSES)}
    ws = sorted(have.values(), key=lambda w: (order.get(w.name, 99), w.name))
    return [w for w in ws if w.active or not active_only]


def resolve_wh(text):
    """The warehouse a typed name means (Arabic spelling relaxed, part of the name is enough)."""
    import re
    n = lambda x: re.sub("[أإآ]", "ا", (x or "").replace("ة", "ه").replace("ى", "ي")).replace(" ", "")
    t = n(text)
    if not t:
        return None
    names = [w.name for w in warehouses(active_only=False)]
    return next((w for w in names if n(w) == t), None) or next((w for w in names if t in n(w)), None) or text.strip()


class NeedTemplate(Exception):
    pass


def pdf_file(wh, data=None):
    """The warehouse's last uploaded PDF on the server disk (kept to mark its columns on).
    With data: save it. Returns the bytes (or None when there is no disk / no file)."""
    import hashlib
    from . import attach
    d = attach.folder()
    if not d:
        return data
    p = os.path.join(d, "lists", hashlib.md5(wh.encode()).hexdigest() + ".pdf")
    if data:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return data
    if os.path.exists(p):
        with open(p, "rb") as f:
            return f.read()
    return None


def save_list(data, filename, wh, by, raw=None):
    """Parse one PDF and replace that warehouse's rows. Returns (wh, rows).
    A warehouse without a built-in reader needs its column template first
    (NeedTemplate); too many unreadable lines = the file's layout changed."""
    import json
    text = raw if raw is not None else pricelists.layout_text(data)
    names = {w.name: w for w in warehouses(active_only=False)}
    if not wh:
        wh = next((n for n in names if n in filename), None) or pricelists.whname(os.path.splitext(filename)[0], text)
    w = names.get(wh)
    if w is None:
        raise ValueError("ما عرفت المستودع، اختاره من القائمة")
    bad = 0
    pdf = pdf_file(wh, data) if data else pdf_file(wh)
    if w.tpl or wh in pricelists.WAREHOUSES:
        rows, bad = pricelists.read(text, os.path.splitext(filename)[0], wh, json.loads(w.tpl) if w.tpl else None, pdf)
    else:
        db.session.add(PriceList(wh=wh, filename=filename[:200], rows=0, by=by, raw=text))
        db.session.commit()
        raise NeedTemplate(wh)
    if not rows or (w.tpl and bad > len(rows)):
        db.session.add(PriceList(wh=wh, filename=filename[:200], rows=0, by=by, raw=text, unread=bad))
        db.session.commit()
        raise NeedTemplate(wh) if w.tpl or wh not in pricelists.WAREHOUSES else ValueError("ما انقرا ولا صنف من الملف")
    pl = PriceList(wh=wh, filename=filename[:200], rows=len(rows), by=by, raw=text, unread=bad)
    db.session.add(pl)
    db.session.flush()
    _store(pl, rows)
    return wh, len(rows)


def _store(pl, rows):
    """Replace the warehouse's rows with these (rows of list pl)."""
    PriceRow.query.filter_by(wh=pl.wh).delete()
    db.session.bulk_save_objects([PriceRow(
        list_id=pl.id, wh=pl.wh, code=r["code"], name=r["name"][:200], exp=r["exp"] or None,
        bonus=",".join("%d+%d" % b for b in r["bonus"]) or None, disc=r["disc"] or 0,
        price=r["price"], unit=pricelists.unit_price(r), cash=bool(r["cash"]),
        tax=r.get("tax"), line=(r.get("line") or "")[:300] or None) for r in rows])
    pl.rows = len(rows)
    db.session.commit()
    _CACHE.clear()


def reread_all():
    """Read every warehouse's current list again from its saved text (after a reader fix),
    in place: same list and date, so N/A marks and list ages don't change."""
    import json
    n = 0
    for w in warehouses(active_only=False):
        pl = PriceList.query.filter_by(wh=w.name).filter(PriceList.rows > 0, PriceList.raw.isnot(None)) \
            .order_by(PriceList.at.desc()).first()
        if not pl:
            continue
        if not (w.tpl or w.name in pricelists.WAREHOUSES):
            continue
        rows = pricelists.read(pl.raw, os.path.splitext(pl.filename)[0], w.name, json.loads(w.tpl) if w.tpl else None,
                               pdf_file(w.name))[0]
        if rows:
            _store(pl, rows)
            n += 1
    return n


def lists_summary():
    out = []
    links = {}
    for m in MatchLink.query.filter_by(status="linked"):
        links.setdefault(m.supplier, set()).add(m.code or m.raw_name)
    for w in warehouses(active_only=False):
        wh = w.name
        pl = PriceList.query.filter_by(wh=wh).filter(PriceList.rows > 0).order_by(PriceList.at.desc()).first()
        linked = 0
        if pl:
            ks = links.get(wh, set())
            linked = sum(1 for (c, n) in db.session.query(PriceRow.code, PriceRow.name).filter_by(wh=wh)
                         if c in ks or n in ks)
        age = (datetime.utcnow() - pl.at).days if pl else None
        out.append({"wh": wh, "w": w, "list": pl, "age": age, "old": age is None or age > 35, "linked": linked})
    return out


_CACHE = {}


def _stamp():
    from .models import Warehouse
    return (tuple(sorted((w.name, bool(w.active)) for w in Warehouse.query.all())),
            db.session.query(db.func.max(SyncLog.id)).scalar(),
            db.session.query(db.func.max(PriceList.id)).scalar(),
            MatchLink.query.count(), date.today())


def offers_and_suggestions(shortage_groups):
    """For each shortage item: offers from linked warehouse rows (cheapest first)
    and, per warehouse without a link, the best name suggestion to confirm."""
    key = frozenset(it["no"] for g in shortage_groups for it in g["rows"])
    st = _stamp()
    hit = _CACHE.get(key)          # one read: another request may clear the cache meanwhile
    if hit and hit[0] == st:
        return hit[1]
    if len(_CACHE) > 6:            # orders and matching pages ask with different item sets
        _CACHE.clear()
    active = [w.name for w in warehouses()]
    rows = PriceRow.query.filter(PriceRow.cash.is_(False), PriceRow.wh.in_(active)).all()
    by_code = {(r.wh, r.code): r for r in rows}
    by_name = {(r.wh, r.name): r for r in rows}
    linked, rejected = {}, set()
    for m in MatchLink.query.all():
        r = by_code.get((m.supplier, m.code)) if m.code else None
        r = r or by_name.get((m.supplier, m.raw_name))
        if m.status == "linked" and m.medicine_no and r:
            linked.setdefault(m.medicine_no, []).append(r)
        elif m.status != "linked":
            rejected.add((m.supplier, m.raw_name))
    recs = [{"wh": r.wh, "name": r.name, "row": r} for r in rows]
    idx = whmatch.Index(recs)
    soon = "%04d-%02d" % ((date.today().year, date.today().month + 3) if date.today().month <= 9
                          else (date.today().year + 1, date.today().month - 9))
    offers, sugg = {}, []
    for g in shortage_groups:
        for it in g["rows"]:
            no = it["no"]
            opts = [r for r in linked.get(no, []) if not r.exp or r.exp >= soon]
            opts.sort(key=lambda r: (r.unit or 9e9, r.wh not in pricelists.PRIORITY, -(int(r.exp.replace("-", "")) if r.exp else 0)))
            offers[no] = opts
            have = {r.wh for r in linked.get(no, [])}
            t = whmatch.norm(it["name"])
            for wh in active:
                if wh in have:
                    continue
                best = None
                for i in idx.cands(wh, t):
                    rec = recs[i]
                    if (wh, rec["name"]) in rejected or whmatch.check(t, rec["_t"]) == "reject":
                        continue
                    sc = whmatch.score(t, rec["_t"]) * 0.6 + whmatch.coverage(t, rec["_t"]) * 0.4
                    if sc >= 0.6 and (best is None or sc > best[0]):
                        best = (sc, rec["row"])
                if best:
                    sugg.append({"no": no, "item": it["name"], "wh": wh, "row": best[1],
                                 "score": round(best[0], 2), "review": whmatch.check(t, whmatch.norm(best[1].name)) != "ok"})
    sugg.sort(key=lambda s: (s["item"].lower(), -s["score"]))
    _CACHE[key] = (st, (offers, sugg))
    return offers, sugg


def decided(row, no, ok):
    """A suggestion was confirmed or rejected: fix the cached results in place
    instead of working everything out again (that took 10+ seconds a click)."""
    st = _stamp()
    soon = "%04d-%02d" % ((date.today().year, date.today().month + 3) if date.today().month <= 9
                          else (date.today().year + 1, date.today().month - 9))
    for key, (_old, (offers, sugg)) in list(_CACHE.items()):
        sugg = [s for s in sugg if s["row"].id != row.id and not (ok and s["no"] == no and s["wh"] == row.wh)]
        if ok and no in offers and not row.cash and (not row.exp or row.exp >= soon):
            offers[no] = sorted(offers[no] + [row], key=lambda r: (r.unit or 9e9, r.wh not in pricelists.PRIORITY,
                                                                  -(int(r.exp.replace("-", "")) if r.exp else 0)))
        _CACHE[key] = (st, (offers, sugg))


def reasons(nos, offers, need_match):
    """Why a shortage item has no warehouse offer, one short line each."""
    want = [n for n in nos if not offers.get(n)]
    if not want:
        return {}
    links = {}
    for m in MatchLink.query.filter(MatchLink.status == "linked", MatchLink.medicine_no.in_(want)):
        links.setdefault(m.medicine_no, []).append(m)
    out = {}
    for no in want:
        why = None
        for m in links.get(no, []):
            r = PriceRow.query.filter_by(wh=m.supplier, name=m.raw_name).first() or \
                (PriceRow.query.filter_by(wh=m.supplier, code=m.code).first() if m.code else None)
            if r is None:
                continue
            if r.cash:
                why = "عند %s بس كاش" % r.wh
            elif r.exp:
                why = "عند %s بس انتهاؤه قريب (%s)" % (r.wh, r.exp)
            if why:
                break
        out[no] = why or ("في اسم مقترح بحاجة تأكيد" if no in need_match else "مش موجود بأي قائمة")
    return out


def search_rows(q, limit=25):
    """Warehouse list rows whose name contains every word of q."""
    words = [w for w in str(q).replace("%", " ").split() if len(w) > 1]
    if not words:
        return []
    qry = PriceRow.query
    for w in words[:4]:
        qry = qry.filter(PriceRow.name.ilike("%" + w + "%"))
    return qry.order_by(PriceRow.unit).limit(limit).all()


def import_decisions(data, by):
    """Matching review file (Excel) -> saved links. Sheets: أكيد / راجع (قرار ✓ = the
    suggested item, a number = that item, ✗ = never this row) and ربط قديم غلط
    (الأصح عنا = "#no" or our exact item name; "ما في" = the old link is rejected)."""
    import io
    import re
    from openpyxl import load_workbook
    from .galaxy import _rows
    names = {}
    for d in _rows("MEDICINE_CARD"):
        names.setdefault(str(d.get("TRADE_NAME") or "").strip(), str(d.get("MEDICINE_NO")))
    rows = {(r.wh, r.name): r.code for r in PriceRow.query}
    links = {(m.supplier, m.raw_name): m for m in MatchLink.query}
    n = {"linked": 0, "rejected": 0, "skipped": 0}

    def put(wh, raw, no):
        if (wh, raw) not in rows and (wh, raw) not in links:
            n["skipped"] += 1
            return
        m = links.get((wh, raw)) or MatchLink(supplier=wh, raw_name=raw)
        m.code = rows.get((wh, raw), m.code)
        m.medicine_no, m.status, m.by = no, "linked" if no else "rejected", by
        db.session.add(m)
        links[(wh, raw)] = m
        n["linked" if no else "rejected"] += 1

    wb = load_workbook(io.BytesIO(data), read_only=True)
    for sheet in wb.sheetnames:
        it = wb[sheet].iter_rows(values_only=True)
        head = [str(h or "").strip() for h in next(it, [])]
        if "قرار" not in head or "المستودع" not in head:
            continue
        col = {h: i for i, h in enumerate(head)}
        for r in it:
            wh, raw = str(r[col["المستودع"]] or "").strip(), str(r[col["الاسم عند المستودع"]] or "")
            dec = str(r[col["قرار"]] or "").strip()
            if "الأصح عنا" in col and not dec:
                dec = str(r[col["الأصح عنا"]] or "").strip()
                m = re.search(r"#\s*(\d+)\s*$", dec)
                no = m.group(1) if m else names.get(dec)
                if no or dec.startswith("ما في"):
                    put(wh, raw, no)
                continue
            if dec in ("✓", "صح", "1"):
                put(wh, raw, str(r[col["رقم المادة"]] or "").split(".")[0])
            elif dec in ("✗", "x", "X", "غلط", "0"):
                put(wh, raw, None)
            elif re.fullmatch(r"#?\d+", dec):
                put(wh, raw, dec.lstrip("#"))
    db.session.commit()
    _CACHE.clear()
    return n
