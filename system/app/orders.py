"""Sent orders vs the purchase invoices that arrived (agreement §4.9-4.10 and
suppliers: arrival remarks with skip / save). Reads PURCHASE_LINES (invoice
lines of the last 60 days) and AGENT_BONUS from the sync."""
from datetime import datetime, timedelta, date
from . import db
from .galaxy import _rows, _no, _name, _num, cached
from .models import OrderLine, ArrivalCheck, Warehouse

LATE_DAYS = 7          # confirmed and not arrived after 7 days = late (red), mohamad 10-12
DRAFT_DAYS = 3         # a draft not confirmed in 3 days = reminder
KEEP_DAYS = 60         # PURCHASE_LINES covers 60 days; older sent lines stop counting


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


def _invoice_index():
    """(agent by name, {(agent, item): invoice lines}), rebuilt after each sync."""
    agents_by_name = {_name(d): _no(d) for d in _rows("MEDICINE_AGENT")}
    inv = {}
    for d in _rows("PURCHASE_LINES"):
        inv.setdefault((_no(d), str(d.get("MEDICINE_NO"))), []).append(d)
    return agents_by_name, inv


def sent_orders(today=None, keep_done=False):
    """Confirmed orders until they arrive complete (mohamad 10-12):
    [{wh, sent, agent, lines: [{line, got, remarks, diff}], arrived, partial,
      late, color: red|yellow|orange}]. Fully arrived without open remarks
    are left out unless keep_done."""
    today = today or date.today()
    since = datetime.utcnow() - timedelta(days=KEEP_DAYS)
    lines = OrderLine.query.filter(OrderLine.status == "sent", OrderLine.sent_at >= since).order_by(OrderLine.sent_at).all()
    if not lines:
        return []
    whs = {w.name: w for w in Warehouse.query.all()}
    agents_by_name, inv = cached(_invoice_index)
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
        rem, diff = [], {}
        if got:
            q, b = _num(got.get("QTY_IMPORT")), _num(got.get("BONUS"))
            if q and q != (l.qty or 0):
                rem.append(("qty", "الكمية %g بدل %d" % (q, l.qty or 0)))
                diff["qty"] = "طلبنا %d" % (l.qty or 0)
            want = _bonus_ratio(l.bonus)
            if want and q and b / q + 1e-9 < want:
                rem.append(("bonus", "البونص %g على %g، أقل من المتفق (%s)" % (b, q, l.bonus)))
                diff["bonus"] = "البونص كان %s" % l.bonus
            pr = _num(got.get("PHARMACY_PRICE"))
            if l.price and pr and pr > l.price * 1.001:
                rem.append(("price", "السعر %.3f أعلى من القائمة %.3f" % (pr, l.price)))
            exp = str(got.get("EXPIRE_DATE") or "")[:10]
            if exp and exp > "2000" and exp < (today + timedelta(days=365)).isoformat():   # 1999-01-01 = no expiry kept
                rem.append(("exp", "انتهاء قريب %s" % exp[:7]))
                diff["exp"] = exp[5:7] + "/" + exp[:4]
        rem = [{"key": "%d:%s" % (l.id, k), "text": t} for k, t in rem if ("%d:%s" % (l.id, k)) not in done]
        g["lines"].append({"line": l, "got": got, "remarks": rem, "diff": diff if rem else {}})
    out = []
    for g in groups.values():
        g["arrived"] = all(x["got"] for x in g["lines"])
        g["partial"] = any(x["got"] for x in g["lines"]) and not g["arrived"]
        g["days"] = (today - g["sent"]).days
        g["late"] = not g["arrived"] and g["days"] > LATE_DAYS
        g["open_remarks"] = sum(len(x["remarks"]) for x in g["lines"])
        g["color"] = "orange" if g["open_remarks"] else ("red" if g["late"] else "yellow")
        if g["arrived"] and not g["open_remarks"] and not keep_done:
            continue
        out.append(g)
    rank = {"red": 0, "orange": 1, "yellow": 2}
    out.sort(key=lambda g: (rank[g["color"]], g["sent"]))
    return out


def booked():
    """{item no: [lines]} still on order: drafts, and confirmed lines that did
    not arrive yet (not cancelled). Taken off the shortages need."""
    out = {}
    since = datetime.utcnow() - timedelta(days=KEEP_DAYS)
    drafts = OrderLine.query.filter_by(status="draft").all()
    for l in drafts:
        out.setdefault(l.medicine_no, []).append(l)
    if OrderLine.query.filter(OrderLine.status == "sent", OrderLine.sent_at >= since).first():
        for g in sent_orders(keep_done=True):
            for x in g["lines"]:
                if not x["got"]:
                    out.setdefault(x["line"].medicine_no, []).append(x["line"])
    return out


def drafts(today=None):
    """Draft orders per warehouse: [(wh, lines, first date, stale)] (stale = over 3 days)."""
    today = today or date.today()
    groups = {}
    for l in OrderLine.query.filter_by(status="draft").order_by(OrderLine.wh, OrderLine.name):
        groups.setdefault(l.wh, []).append(l)
    out = []
    for wh, ls in sorted(groups.items()):
        first = min((l.at.date() for l in ls if l.at), default=today)
        out.append({"wh": wh, "lines": ls, "first": first, "stale": (today - first).days >= DRAFT_DAYS})
    return out


def reminders(today=None):
    """Home reminders: drafts not confirmed in 3 days, confirmed orders not arrived in 7."""
    out = []
    for d in drafts(today):
        if d["stale"]:
            out.append({"kind": "draft", "wh": d["wh"], "date": d["first"]})
    for g in sent_orders(today):
        if g["late"]:
            out.append({"kind": "late", "wh": g["wh"], "date": g["sent"]})
    return out


def late_count():
    return len(reminders())


def agent_last_bonus(agent_no, medicine_no):
    for d in _rows("AGENT_BONUS"):
        if _no(d) == str(agent_no) and str(d.get("MEDICINE_NO")) == str(medicine_no):
            return d
    return None


def last_bought():
    """{item: latest purchase invoice date "YYYY-MM-DD"} from PURCHASE_LINES."""
    out = {}
    for d in _rows("PURCHASE_LINES"):
        no, day = str(d.get("MEDICINE_NO")), str(d.get("INVOICE_DATE") or "")[:10]
        if day > out.get(no, ""):
            out[no] = day
    return out


def _deals():
    """{item: [deal lines]} bonus/discount purchases of the last 12 months
    (DEAL_LINES sync; until it arrives, the deal lines of PURCHASE_LINES)."""
    src = _rows("DEAL_LINES") or _rows("PURCHASE_LINES")
    agents = {_no(d): _name(d) for d in _rows("MEDICINE_AGENT")}
    out = {}
    for d in src:
        b, dc, dv = _num(d.get("BONUS")), _num(d.get("DISCOUNT")), _num(d.get("DISCOUNT_VALUE"))
        if not (b > 0 or dc > 0 or dv > 0):
            continue
        out.setdefault(str(d.get("MEDICINE_NO")), []).append({
            "date": str(d.get("INVOICE_DATE") or "")[:10], "agent": agents.get(_no(d), _no(d)),
            "qty": _num(d.get("QTY_IMPORT")), "bonus": b, "disc": dc, "disc_val": dv,
            "price": _num(d.get("PHARMACY_PRICE")), "branch": "Pharmacity" if str(d.get("COST_CENTER")) == "1" else "H2O"})
    for v in out.values():
        v.sort(key=lambda x: x["date"], reverse=True)
    return out


def deals(item):
    return cached(_deals).get(str(item), [])
