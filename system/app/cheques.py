"""Cheques entered in our system: list, sequence check, day-by-day cover."""
import calendar
from datetime import date, timedelta
from .models import Cheque, Setting, Obligation
from . import db

STATUSES = ["صادر", "مسلّم", "مصروف", "راجع", "ملغى"]
OPEN = ("صادر", "مسلّم")          # still to be cashed from the bank


def bank_balance():
    s = db.session.get(Setting, "bank_balance")
    try:
        return float(s.value) if s else 0.0
    except ValueError:
        return 0.0


def sequence_note(cheques):
    """Missing numbers in the printed range and duplicates (cancelled count
    as present). Only numeric cheque numbers are checked."""
    nums = [c.number for c in cheques if c.number.isdigit() and c.kind != "يدوي"]   # printed book only
    if not nums:
        return "ما في شيكات لسا", True
    ints = [int(n) for n in nums]
    width = max(len(n) for n in nums)
    lo, hi = min(ints), max(ints)
    seen, dup = set(), set()
    for n in ints:
        (dup if n in seen else seen).add(n)
    missing = [n for n in range(lo, hi + 1) if n not in seen]
    f = lambda n: str(n).zfill(width)
    parts = ["التسلسل %s – %s" % (f(lo), f(hi))]
    parts.append("ناقص: " + "، ".join(map(f, missing[:10])) + (" …" if len(missing) > 10 else "")
                 if missing else "كامل ✓")
    parts.append("مكرر: " + "، ".join(map(f, sorted(dup))) if dup else "ما في مكرر ✓")
    return " · ".join(parts), not missing and not dup


def bank_day(d):
    """Banks close Friday and Saturday: a cheque dated then is cashed on Sunday."""
    return d + timedelta(days={4: 2, 5: 1}.get(d.weekday(), 0))


def obligation_days(start, end):
    """Monthly obligations falling between start and end: {date: [obligation]}."""
    out = {}
    for o in Obligation.query.filter(db.or_(Obligation.deferred.is_(None), Obligation.deferred.is_(False))).all():
        y, m = start.year, start.month
        while date(y, m, 1) <= end:
            d = date(y, m, min(max(o.day or 1, 1), calendar.monthrange(y, m)[1]))
            if start <= d <= end and (not o.until or d <= o.until):
                out.setdefault(bank_day(d), []).append(o)
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def day_by_day(cheques, balance, today=None):
    """Open cheques and monthly obligations grouped by date, with the bank
    balance after each day."""
    today = today or date.today()
    days = {}
    for c in cheques:
        if c.status in OPEN:
            b = bank_day(c.due_date)
            days[b] = days.get(b, 0.0) + c.amount
    end = max(list(days) + [today + timedelta(days=92)])
    for d, obs in obligation_days(today, end).items():
        days[d] = days.get(d, 0.0) + sum(o.amount for o in obs)
    out, run, short_from = [], balance, None
    for d in sorted(days):
        if d < today:            # the balance is today's: older open cheques are listed, not counted
            out.append({"day": d, "total": days[d], "after": None})
            continue
        run -= days[d]
        out.append({"day": d, "total": days[d], "after": run})
        if run < 0 and short_from is None:
            short_from = (d, -run)
    return out, short_from


# ---- one-time import of mohamad's cheques Excel (read only; he reviews before anything is saved) ----

def _norm(s):
    import re
    s = str(s or "").strip()
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ة", "ه"), ("ى", "ي")):
        s = s.replace(a, b)
    s = re.sub(r"\bال", "", s)
    return re.sub(r"[^\w]+", "", s)


def suggest_agent(name, agents, used=None):
    """Best supplier for a short name from the Excel ('' when unsure).
    used: agent -> recent invoices, so the account we really buy from wins."""
    n, used = _norm(name), used or {}
    if len(n) < 2:
        return ""
    hits = [(no, nm) for no, nm in agents if n in _norm(nm)]
    hits.sort(key=lambda a: (-used.get(a[0], 0), len(a[1])))
    if len(hits) > 1 and not used.get(hits[0][0]):     # several names fit and we buy from none: ask
        return ""
    return "%s · %s" % (hits[0][1], hits[0][0]) if hits else ""


def read_cheques_excel(data, today=None):
    """Month sheets (MMYYYY / MM-YYYY): day | number | name | value | paid | reserved | net.
    Returns open cheques, cashed 2026 cheques, cancelled numbers, obligations, deferred."""
    import io, openpyxl
    today = today or date.today()
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    num = lambda v: float(v) if isinstance(v, (int, float)) else 0.0
    cheques, obl, deferred, cancelled = [], {}, [], []
    for ws in wb.worksheets:
        t = ws.title.replace("-", "").strip()
        if t == "x":
            for r in ws.iter_rows(values_only=True):
                r = list(r) + [None] * 4
                if str(r[3] or "").strip() == "ملغي" and str(r[2] or "").strip().isdigit():
                    cancelled.append(str(r[2]).strip())
            continue
        if not (t.isdigit() and len(t) == 6):
            continue
        y, m = int(t[2:]), int(t[:2])
        if not (1 <= m <= 12) or y < 2026:
            continue
        for r in ws.iter_rows(min_row=2, values_only=True):
            r = list(r) + [None] * 12
            name, val = str(r[3] or "").strip(), num(r[4])
            if not name or val <= 0 or name in ("الرصيد", "رصيد", "المؤجل"):
                continue
            try:
                d = int(float(r[1])) if not hasattr(r[1], "day") else r[1].day
                due = date(y, m, min(d, calendar.monthrange(y, m)[1]))
            except (TypeError, ValueError):
                due = date(y, m, 1)
            no = str(r[2] or "").strip()
            no = no[:-2] if no.endswith(".0") else no
            paid, held, net = num(r[5]), num(r[6]), num(r[7])
            if no.isdigit():
                status = "مصروف" if paid >= val - 0.005 else "صادر"
                cheques.append({"no": no, "name": name, "amount": val, "due": due.isoformat(), "status": status,
                                "note": str(r[11] or "").strip()[:100]})
            elif held > 0 and due.strftime("%Y-%m") >= today.strftime("%Y-%m"):
                deferred.append({"name": name, "amount": held, "note": "محجوز من %s" % due.strftime("%m/%Y")})
            elif due.strftime("%Y-%m") >= today.strftime("%Y-%m"):
                o = obl.setdefault((name, val), {"name": name, "amount": val, "day": due.day, "until": due.isoformat(), "months": 0})
                o["months"] += 1
                o["until"] = max(o["until"], due.isoformat())
    last = max((o["until"] for o in obl.values()), default="")[:7]
    for o in obl.values():          # still there in the last month of the file = no known end
        if o["until"][:7] == last:
            o["until"] = ""
    nos = {c["no"] for c in cheques}
    return {"cheques": cheques, "cancelled": [n for n in dict.fromkeys(cancelled) if n not in nos],
            "obligations": sorted(obl.values(), key=lambda o: (o["day"], o["name"])), "deferred": deferred}


def apply_import(d, names, take_ob, take_df, take_paid, by):
    """Save the reviewed import. names: Excel name -> 'supplier · no' or ''."""
    import re
    have = {c.number for c in Cheque.query.all()}
    n = 0
    for c in d["cheques"]:
        if c["no"] in have or (c["status"] == "مصروف" and not take_paid):
            continue
        m = re.search(r"(\d+)\s*$", names.get(c["name"], "") or "")
        db.session.add(Cheque(number=c["no"], agent_no=m.group(1) if m else "", payee=None if m else c["name"],
                              amount=c["amount"], due_date=date.fromisoformat(c["due"]), kind="مطبوع",
                              status=c["status"], by=by))
        have.add(c["no"])
        n += 1
    lo = min((int(c["no"]) for c in d["cheques"]), default=0)
    for no in d["cancelled"]:
        if no not in have and int(no) >= lo:          # older cancelled numbers only widen the range
            db.session.add(Cheque(number=no, agent_no="", payee="ملغى", amount=0, due_date=date.today(),
                                  kind="مطبوع", status="ملغى", by=by))
            n += 1
    for i, o in enumerate(d["obligations"]):
        if i in take_ob:
            db.session.add(Obligation(name=o["name"], amount=o["amount"], day=o["day"],
                                      until=date.fromisoformat(o["until"]) if o["until"] else None))
    for i, o in enumerate(d["deferred"]):
        if i in take_df:
            db.session.add(Obligation(name=o["name"], amount=o["amount"], deferred=True, note=o["note"]))
    db.session.commit()
    return n


# ---- Printing on the bank's cheque paper (Arab Bank, measured from mohamad's scan 12-12) ----
# mm from the cheque's top-left corner: (left, line_y, width). Text sits on the printed line.
PAPER = (163, 80)
FIELDS = {"date": (8, 19, 29), "payee": (12, 30.5, 140), "words1": (17, 38.5, 82),
          "words2": (4, 45.6, 90), "jd": (114.5, 46, 31), "fils": (145.5, 46, 13),
          "cross": (59, 22.5, 44)}

_ONES = ["", "واحد", "اثنان", "ثلاثة", "أربعة", "خمسة", "ستة", "سبعة", "ثمانية", "تسعة", "عشرة",
         "أحد عشر", "اثنا عشر", "ثلاثة عشر", "أربعة عشر", "خمسة عشر", "ستة عشر", "سبعة عشر",
         "ثمانية عشر", "تسعة عشر"]
_TENS = ["", "", "عشرون", "ثلاثون", "أربعون", "خمسون", "ستون", "سبعون", "ثمانون", "تسعون"]
_HUND = ["", "مائة", "مئتان", "ثلاثمائة", "أربعمائة", "خمسمائة", "ستمائة", "سبعمائة", "ثمانمائة", "تسعمائة"]


def _u1000(n):
    h, r = divmod(n, 100)
    parts = [_HUND[h]] if h else []
    if r:
        parts.append(_ONES[r] if r < 20 else (_ONES[r % 10] + " و" if r % 10 else "") + _TENS[r // 10])
    return " و".join(parts)


def _group(n, one, two, few, many):
    if n == 1: return one
    if n == 2: return two
    return _u1000(n) + " " + (few if 3 <= n <= 10 else many)


def words(amount):
    """Amount in Arabic words for the cheque: 598 -> خمسمائة وثمانية وتسعون دينار فقط لا غير."""
    jd, fils = divmod(int(round(float(amount) * 1000)), 1000)
    m, rest = divmod(jd, 1_000_000)
    k, u = divmod(rest, 1000)
    parts = ([_group(m, "مليون", "مليونان", "ملايين", "مليون")] if m else []) + \
            ([_group(k, "ألف", "ألفان", "آلاف", "ألف")] if k else []) + ([_u1000(u)] if u else [])
    txt = (" و".join(parts) or "صفر") + " دينار"
    if fils:
        txt += " و" + _u1000(fils) + " فلس"
    return txt.replace("مئتان ألف", "مئتا ألف") + " فقط لا غير"


def print_offset():
    s = db.session.get(Setting, "chq_offset")
    try:
        x, y = (float(v) for v in s.value.split(","))
        return x, y
    except (AttributeError, ValueError):
        return 0.0, 0.0
