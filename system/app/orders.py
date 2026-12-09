"""Sent orders vs the purchase invoices that arrived (agreement §4.9-4.10 and
suppliers: arrival remarks with skip / save). Reads PURCHASE_LINES (invoice
lines of the last 60 days) and AGENT_BONUS from the sync."""
from datetime import datetime, timedelta, date
from . import db
from .galaxy import _rows, _no, _name, _num
from .models import OrderLine, ArrivalCheck, Warehouse

LATE_DAYS = 3


def _agent_of(wh, agents_by_name, whs):
    w = whs.get(wh)
    if w and w.agent_no:
        return w.agent_no
    return agents_by_name.get(wh.strip())


def _bonus_ratio(b):
    """'5+1,10+3' -> best free/paid ratio; invoice: BONUS units for QTY."""
    best = 0.0
    for part in (b or "").split(","):
        try:
            a, f = part.split("+")
            best = max(best, int(f) / int(a))
        except (ValueError, ZeroDivisionError):
            pass
    return best


def sent_orders(today=None):
    """[{wh, sent, agent, lines: [{line, got, remarks: [{key, text}]}], arrived, late}]"""
    today = today or date.today()
    since = datetime.utcnow() - timedelta(days=30)
    lines = OrderLine.query.filter(OrderLine.status == "sent", OrderLine.sent_at >= since).order_by(OrderLine.sent_at).all()
    if not lines:
        return []
    whs = {w.name: w for w in Warehouse.query.all()}
    agents_by_name = {_name(d): _no(d) for d in _rows("MEDICINE_AGENT")}
    inv = {}
    for d in _rows("PURCHASE_LINES"):
        inv.setdefault((_no(d), str(d.get("MEDICINE_NO"))), []).append(d)
    done = {c.key: c.state for c in ArrivalCheck.query.all()}
    groups = {}
    for l in lines:
        g = groups.setdefault((l.wh, l.sent_at.date()), {"wh": l.wh, "sent": l.sent_at.date(), "lines": [],
                                                          "agent": _agent_of(l.wh, agents_by_name, whs)})
        got = None
        for d in sorted(inv.get((g["agent"], l.medicine_no), []), key=lambda d: str(d.get("INVOICE_DATE"))):
            if str(d.get("INVOICE_DATE") or "") >= l.sent_at.date().isoformat():
                got = d
                break
        rem = []
        if got:
            q, b = _num(got.get("QTY_IMPORT")), _num(got.get("BONUS"))
            if q and q != (l.qty or 0):
                rem.append(("qty", "الكمية %g بدل %d" % (q, l.qty or 0)))
            want = _bonus_ratio(l.bonus)
            if want and q and b / q + 1e-9 < want:
                rem.append(("bonus", "البونص %g على %g، أقل من المتفق (%s)" % (b, q, l.bonus)))
            pr = _num(got.get("PHARMACY_PRICE"))
            if l.price and pr and pr > l.price * 1.001:
                rem.append(("price", "السعر %.3f أعلى من القائمة %.3f" % (pr, l.price)))
            exp = str(got.get("EXPIRE_DATE") or "")[:10]
            if exp and exp > "2000" and exp < (today + timedelta(days=365)).isoformat():   # 1999-01-01 = no expiry kept
                rem.append(("exp", "انتهاء قريب %s" % exp[:7]))
        rem = [{"key": "%d:%s" % (l.id, k), "text": t} for k, t in rem if ("%d:%s" % (l.id, k)) not in done]
        g["lines"].append({"line": l, "got": got, "remarks": rem})
    out = []
    for g in groups.values():
        g["arrived"] = all(x["got"] for x in g["lines"])
        g["partial"] = any(x["got"] for x in g["lines"]) and not g["arrived"]
        g["late"] = not g["arrived"] and (today - g["sent"]).days > LATE_DAYS
        g["open_remarks"] = sum(len(x["remarks"]) for x in g["lines"])
        out.append(g)
    out.sort(key=lambda g: (not g["late"], g["arrived"] and not g["open_remarks"], g["sent"]))
    return out


def late_count():
    return sum(1 for g in sent_orders() if g["late"])


def agent_last_bonus(agent_no, medicine_no):
    for d in _rows("AGENT_BONUS"):
        if _no(d) == str(agent_no) and str(d.get("MEDICINE_NO")) == str(medicine_no):
            return d
    return None
