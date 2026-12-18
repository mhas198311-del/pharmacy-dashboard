"""Read helpers over the pharmacy-program mirror (GalaxyRow). READ-ONLY.

Supplier balance (agreement + mohamad 08-12): the program's own balances are
not accurate, so balance = opening balance mohamad enters (with its date)
+ credit purchase invoices - official returns after that date - our payments
(payments come from our own receipts screen, not built yet).
"""
import threading
from datetime import date, timedelta
from sqlalchemy import event
from sqlalchemy.orm import Session
from . import db
from .models import GalaxyRow, SupplierOpening, Receipt, SupplierTerm

CREDIT = "3"   # PURCHASE_INVOICE.PAYMENT_TYPE: 3 = on account (1 cash, 2 cheque)


def _num(v, default=0.0):
    try:
        s = str(v).strip().replace(",", "")
        return float(s) if s not in ("", "None") else default
    except (TypeError, ValueError):
        return default


def _rows(table):
    for seen in getattr(_TRACK, "stack", ()):     # cached(): remember which tables a result read
        seen.add(table)
    return [d for (d,) in db.session.query(GalaxyRow.data)
            .filter(GalaxyRow.source_table == table).all()]


def _no(d):
    return str(d.get("MED_AGENT_NO") or "").strip()


def _name(d):
    return (d.get("MED_AGENT_NAME_A") or d.get("MED_AGENT_NAME") or "").strip()


def _gmoves():
    """Pharmacy-program part of the statements (credit invoices, official returns)
    for every supplier; read once per sync (24k invoices made every supplier page slow)."""
    out = {}
    for d in _rows("PURCHASE_INVOICE"):
        no = _no(d)
        if str(d.get("PAYMENT_TYPE")) != CREDIT:
            continue
        out.setdefault(no, []).append({
            "date": str(d.get("INVOICE_DATE") or ""), "desc": "فاتورة شراء",
            "number": str(d.get("INVOICE_NO") or ""),
            "debit": _num(d.get("TOTAL_INVOICE")), "credit": 0.0})
    for d in _rows("RETURN_INVOICE"):
        out.setdefault(_no(d), []).append({
            "date": str(d.get("RETURN_DATE") or ""), "desc": "مرتجع رسمي",
            "number": str(d.get("RETURN_INVOICE_NO") or d.get("SERIAL_NO") or ""),
            "debit": 0.0, "credit": _num(d.get("INVOICE_VALUE"))})
    return out


def _moves(agent_no=None):
    """Statement lines per supplier: credit invoices (debit), official
    returns and our receipts (credit). {agent_no: [line, ...]} sorted by date."""
    g = cached(_gmoves)
    out = {k: list(v) for k, v in g.items() if not agent_no or k == agent_no}
    q = Receipt.query if not agent_no else Receipt.query.filter_by(agent_no=agent_no)
    for r in q.all():
        out.setdefault(r.agent_no, []).append({
            "date": r.date.isoformat(), "desc": "وصل قبض · " + (r.method or ""),
            "number": r.number or "", "debit": 0.0, "credit": r.amount})
    for v in out.values():
        v.sort(key=lambda m: m["date"])
    return out


DEFAULT_TERMS = {"days": 60, "basis": "inv", "stmt_day": 1, "order_day": 3}


def terms():
    """{agent_no: {days, basis, stmt_day, order_day}} with "*" = defaults;
    missing values fall back to "*" then DEFAULT_TERMS."""
    rows = {t.agent_no: t for t in SupplierTerm.query.all()}
    base = dict(DEFAULT_TERMS)
    if "*" in rows:
        base.update({k: getattr(rows["*"], k) for k in base if getattr(rows["*"], k) not in (None, "")})
    out = {"*": base}
    for no, t in rows.items():
        if no != "*":
            out[no] = dict(base, **{k: getattr(t, k) for k in base if getattr(t, k) not in (None, "")})
    return out


def _term(tm, agent_no):
    return tm.get(str(agent_no), tm["*"])


def _month_day(y, m, day):
    y, m = y + (m - 1) // 12, (m - 1) % 12 + 1
    return date(y, m, min(max(int(day), 1), 28))


def month_start(day, today=None):
    """Most recent date with this day of month, on or before today."""
    t = today or date.today()
    d = _month_day(t.year, t.month, day)
    return d if d <= t else _month_day(t.year, t.month - 1, day)


def order_target(agent_no, tm=None, today=None):
    """Stock must last until next order-month start + 7 days."""
    from datetime import timedelta
    tm = tm or terms()
    s = month_start(_term(tm, agent_no)["order_day"], today)
    return _month_day(s.year, s.month + 1, _term(tm, agent_no)["order_day"]) + timedelta(days=7)


def due_date(agent_no, inv_date, tm=None):
    """When an invoice must be paid: invoice date + days, or the statement
    date that closes its period + days."""
    from datetime import timedelta
    tm = tm or terms()
    t = _term(tm, agent_no)
    d = date.fromisoformat(inv_date[:10])
    if t["basis"] == "stmt":
        st = month_start(t["stmt_day"], d)
        d = _month_day(st.year, st.month + 1, t["stmt_day"])
    return d + timedelta(days=int(t["days"] or 0))


def due_now(agent_no, balance, moves, tm=None, today=None):
    """Part of the balance already due: balance minus invoices not yet due."""
    if balance is None:
        return None
    today = (today or date.today())
    later = sum(m["debit"] for m in moves if m["debit"] and m["desc"] == "فاتورة شراء"
                and due_date(agent_no, m["date"], tm) > today)
    return round(max(0.0, balance - later), 3)


def _balance(opening, moves):
    """Opening + moves on/after its date. None when no opening entered yet."""
    if opening is None:
        return None
    since = opening.date.isoformat()
    return round(opening.amount + sum(m["debit"] - m["credit"]
                                      for m in moves if m["date"] >= since), 3)


def suppliers():
    """All suppliers: name, balance (None until an opening is entered) and
    last invoice date. Most recently active first."""
    openings = {o.agent_no: o for o in SupplierOpening.query.all()}
    moves = _moves()
    out = []
    for no, d in cached(_agents_by_no).items():
        if not no:
            continue
        mv = moves.get(no, [])
        out.append({"no": no, "name": _name(d) or ("مورد " + no),
                    "balance": _balance(openings.get(no), mv),
                    "last": mv[-1]["date"] if mv else ""})
    out.sort(key=lambda s: s["last"], reverse=True)
    return out


def _agents_by_no():
    return {_no(d): d for d in _rows("MEDICINE_AGENT")}


def _pending_vouchers():
    out = {}
    for d in _rows("RETURN_DEBIT_VOUCHER_TIT"):
        if str(d.get("RETURN_FLAG")) == "0":
            out.setdefault(_no(d), []).append(d)
    return out


def supplier_detail(agent_no, since=None):
    """One supplier with its statement from `since` (default: start of last
    month), opening line first and a running balance."""
    agent_no = str(agent_no).strip()
    agent = cached(_agents_by_no).get(agent_no)
    if agent is None:
        return None
    op = db.session.get(SupplierOpening, agent_no)
    moves = _moves(agent_no).get(agent_no, [])
    tm = terms()
    if since is None:     # previous statement period + the current one
        st = month_start(_term(tm, agent_no)["stmt_day"])
        since = _month_day(st.year, st.month - 1, _term(tm, agent_no)["stmt_day"])
    stmt = []
    if op is not None:
        start = max(since, op.date).isoformat()
        run = _balance(op, [m for m in moves if m["date"] < start])
        stmt.append({"date": start, "desc": "رصيد أول المدة", "number": "",
                     "debit": None, "credit": None, "balance": run})
        for m in moves:
            if m["date"] >= start:
                run = round(run + m["debit"] - m["credit"], 3)
                stmt.append(dict(m, balance=run))
    else:   # no opening yet: show the moves only, without a balance
        stmt = [dict(m, balance=None) for m in moves
                if m["date"] >= since.isoformat()]
    pending = cached(_pending_vouchers).get(agent_no, [])
    return {"no": agent_no, "name": _name(agent),
            "pending_returns": len(pending),
            "pending_value": round(sum(_num(d.get("TOTAL_VOUCHER")) for d in pending), 3),
            "payment_term": str(agent.get("PAYMENT_TERM") or "").strip(),
            "opening": op, "balance": _balance(op, moves), "statement": stmt,
            "due": due_now(agent_no, _balance(op, moves), moves, tm), "terms": _term(tm, agent_no)}


# ---- Near-expiry sheet ------------------------------------------------------
BRANCH_CC = {"H2O": ("0", ""), "Pharmacity": ("1",)}   # empty centre = H2O (assumed 08-12)


def _add_months(d, n):
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, min(d.day, 28))


def near_expiry(branch="H2O", months=6, today=None, kind=None):
    """Shelf stock (places 1 + 3) of one branch expiring within `months`,
    grouped class -> scientific name -> items (nearest expiry first, then
    biggest qty). Returns [{"group", "names": [{"name", "items": [...]}]}]."""
    today = today or date.today()
    lo, hi = today.isoformat(), _add_months(today, months).isoformat()
    red = _add_months(today, 2).isoformat()
    ccs = BRANCH_CC.get(branch, ("0", ""))
    items = {str(d.get("MEDICINE_NO")): d for d in _rows("MEDICINE_CARD")}
    classes = {str(d.get("MEDICINE_CLASS_CODE")): (d.get("MEDICINE_CLASS_DESC") or
               d.get("MEDICINE_CLASS_DESC_A") or "").strip()
               for d in _rows("MEDICINE_CLASS")}
    sci_names = {str(d.get("NAME_CODE")): (d.get("SCIENTIFIC_NAME") or "").strip()
                 for d in _rows("SCIENTIFIC_NAME_CODE")}
    sci = {}
    for d in _rows("MEDICINE_DTL_CARD"):
        n = sci_names.get(str(d.get("NAME_CODE")))
        if n:
            sci.setdefault(str(d.get("MEDICINE_NO")), []).append(n)

    lots = {}   # (medicine, expiry) -> qty
    for d in _rows("CHAIN_MED_INVENTORY"):
        exp = str(d.get("EXPIRE_DATE") or "")
        if (str(d.get("MEDICINE_PLACE_CODE")) not in ("1", "3")
                or str(d.get("COST_CENTER") or "") not in ccs
                or not (lo <= exp <= hi)):
            continue
        q = _num(d.get("QTY"))
        if q > 0:
            k = (str(d.get("MEDICINE_NO")), exp)
            lots[k] = lots.get(k, 0) + q

    tree = {}
    for (no, exp), q in lots.items():
        it = items.get(no, {})
        if kind and (str(it.get("PRODUCT_SPEC_CODE")) in MEDICINE_SPECS) != (kind == "drug"):
            continue
        group = classes.get(str(it.get("MEDICINE_CLASS_CODE")), "") or "Other"
        name = " + ".join(sorted(set(sci.get(no, [])))) or "—"
        tree.setdefault(group, {}).setdefault(name, []).append({
            "trade": (it.get("TRADE_NAME") or no).strip(),
            "expiry": exp[5:7] + "/" + exp[:4], "red": exp <= red,
            "exp": exp, "qty": int(q) if q == int(q) else q})
    out = []
    for g in sorted(tree, key=lambda s: (s == "Other", s)):
        names = []
        for n in sorted(tree[g], key=lambda s: (s == "—", s.lower())):
            its = sorted(tree[g][n], key=lambda i: (i["exp"], -i["qty"]))
            names.append({"name": n, "rows": its})
        out.append({"group": g, "names": names})
    return out


def supplier_stock(agent_no, months=6, today=None):
    """A supplier's items in our stock. Returns (warehouse, expiring):
    warehouse = place 2 lots; expiring = lots in any place expiring within
    `months` (or already expired), with H2O / Pharmacity / warehouse qty."""
    today = today or date.today()
    hi = _add_months(today, months).isoformat()
    now = today.isoformat()
    agent_no = str(agent_no).strip()
    mine = {str(d.get("MEDICINE_NO")): (d.get("TRADE_NAME") or "").strip()
            for d in _rows("MEDICINE_CARD") if _no(d) == agent_no}
    wh, exp = {}, {}
    for d in _rows("CHAIN_MED_INVENTORY"):
        no = str(d.get("MEDICINE_NO"))
        q = _num(d.get("QTY"))
        if no not in mine or q <= 0:
            continue
        e = str(d.get("EXPIRE_DATE") or "")
        if e[:4] == "1999":          # 1999-01-01 = no expiry kept
            e = ""
        place = str(d.get("MEDICINE_PLACE_CODE"))
        strip = str(d.get("QTY_TYPE") or "1") == "2"          # 2 = strips (فرط), not boxes
        cost = _num(d.get("AVG_COST")) or _num(d.get("PURCHASE_AVG"))   # actual cost per unit
        if place == "2":
            r = wh.setdefault((no, e), {"qty": 0, "strips": 0, "value": 0.0})
            r["strips" if strip else "qty"] += q
            r["value"] += q * cost
        if e and e <= hi:
            col = "wh" if place == "2" else (
                "ph" if str(d.get("COST_CENTER") or "") == "1" else "h2o")
            r = exp.setdefault((no, e), {"h2o": 0, "ph": 0, "wh": 0, "qty": 0, "strips": 0, "value": 0.0})
            if strip:
                r["strips"] += q
            else:
                r[col] += q
                r["qty"] += q
            r["value"] += q * cost
    fmt = lambda e: (e[5:7] + "/" + e[:4]) if e else ""
    warehouse = sorted((dict(v, trade=mine[n], expiry=fmt(e), expired=bool(e) and e < now, exp=e)
                        for (n, e), v in wh.items()), key=lambda r: (r["exp"], r["trade"]))
    expiring = sorted((dict(v, trade=mine[n], expiry=fmt(e), expired=e < now, exp=e)
                       for (n, e), v in exp.items()), key=lambda r: (r["exp"], r["trade"]))
    return warehouse, expiring


# ---- Shortages (agreement: النواقص والتزويد) ---------------------------------
def target_date(today=None):
    """Transfers between the branches cover until the 7th of next month (mohamad 13-12)."""
    t = today or date.today()
    return date(t.year + (t.month == 12), t.month % 12 + 1, 7)


def _boxes(item, qty_type, q):
    """Convert a strip (2) / piece (3) quantity to boxes using the item card:
    TAPE_NO = strips per box, PILLS_NO = pieces per box (checked 08-12 on
    real items, e.g. Panadol Extra 72 = 6 strips, Alfalyte 50 sachets = 50)."""
    t = str(qty_type or "1")
    if t == "1":
        return q
    per = _num(item.get("TAPE_NO" if t == "2" else "PILLS_NO")) or 0
    return q / per if per else 0


def _custom_sold(today=None):
    """Quantities staff ordered on top of the sales for one customer ("مخصص")
    that already arrived: that one-off sale must not raise the sales rate
    (agreement §3 and mohamad 09-12). {(no, br): {"q30", "q180", "q365"}}."""
    from datetime import datetime, timedelta
    from .models import ItemRequest
    now = datetime.utcnow()
    out = {}
    for r in ItemRequest.query.filter(ItemRequest.mode == "custom", ItemRequest.medicine_no.isnot(None),
                                      ItemRequest.status.in_(("arrived", "closed")),
                                      ItemRequest.at >= now - timedelta(days=365)):
        k = (str(r.medicine_no), "ph" if r.branch == "Pharmacity" else "h2o")
        q = out.setdefault(k, {"q30": 0.0, "q180": 0.0, "q365": 0.0})
        age = (now - r.at).days if r.at else 0
        for col, days in (("q30", 30), ("q180", 180), ("q365", 365)):
            if age <= days:
                q[col] += r.qty or 0
    return out


def _sales_stock():
    """items, sales {(no, br): {q30,q180,q365}} in boxes, sellable stock
    {(no, br): boxes} (places 1 + 3). br = "h2o" | "ph"."""
    items = {str(d.get("MEDICINE_NO")): d for d in _rows("MEDICINE_CARD")}
    sales = {}
    for d in _rows("SALES_SUMMARY"):
        no = str(d.get("MEDICINE_NO"))
        it = items.get(no)
        if it is None:
            continue
        br = "ph" if str(d.get("COST_CENTER")) == "1" else "h2o"
        s = sales.setdefault((no, br), {"q30": 0.0, "q180": 0.0, "q365": 0.0})
        for k, col in (("q30", "Q30"), ("q180", "Q180"), ("q365", "Q365")):
            s[k] += _boxes(it, d.get("SALES_TYPE"), _num(d.get(col)))
    for k, q in _custom_sold().items():
        s = sales.get(k)
        if s:
            for col in ("q30", "q180", "q365"):
                s[col] = max(0.0, s[col] - q[col])
    stock = {}
    for d in _rows("CHAIN_MED_INVENTORY"):
        if str(d.get("MEDICINE_PLACE_CODE")) not in ("1", "3"):
            continue
        no = str(d.get("MEDICINE_NO"))
        it = items.get(no)
        if it is None:
            continue
        br = "ph" if str(d.get("COST_CENTER") or "") == "1" else "h2o"
        stock[(no, br)] = stock.get((no, br), 0) + _boxes(it, d.get("QTY_TYPE"), _num(d.get("QTY")))
    return items, sales, stock


def _lots(items):
    """Sellable lots per item and branch, nearest expiry first:
    {(no, br): [(expiry date or None, boxes)]}."""
    out = {}
    for d in _rows("CHAIN_MED_INVENTORY"):
        if str(d.get("MEDICINE_PLACE_CODE")) not in ("1", "3"):
            continue
        no = str(d.get("MEDICINE_NO"))
        it = items.get(no)
        if it is None:
            continue
        q = _boxes(it, d.get("QTY_TYPE"), _num(d.get("QTY")))
        if q <= 0:
            continue
        try:
            exp = date.fromisoformat(str(d.get("EXPIRE_DATE") or "")[:10])
        except ValueError:
            exp = None
        br = "ph" if str(d.get("COST_CENTER") or "") == "1" else "h2o"
        out.setdefault((no, br), []).append((exp, q))
    for v in out.values():
        v.sort(key=lambda x: x[0] or date.max)
    return out


def _on_offer(today=None):
    """(no, br) put on a near-expiry offer by us, now or in the last 2 months:
    the clearance raised last month's sales, so the yearly average is used
    (agreement "قفزة المبيع" rule 1)."""
    from datetime import timedelta
    from .models import Offer
    today = today or date.today()
    out = set()
    for o in Offer.query.filter(Offer.status.in_(("on", "ended"))):
        if o.status == "ended" and (not o.ended_at or o.ended_at < today - timedelta(days=60)):
            continue
        out.add((str(o.medicine_no), "ph" if o.branch == "Pharmacity" else "h2o"))
    return out


def _rate(s, flat=False):
    """Monthly sales rate: the higher of the yearly average and the last 30 days,
    or the yearly average alone while a clearance offer distorts last month."""
    if not s or s["q365"] <= 0:
        return 0.0
    return s["q365"] / 12 if flat else max(s["q365"] / 12, s["q30"])


def _spike(s):
    """Last 30 days more than double the monthly average (agreement: flag it)."""
    return bool(s) and s["q365"] > 0 and s["q30"] > 2 * s["q365"] / 12 and s["q30"] >= 2


def _need(s, days, flat=False):
    """Boxes needed until the target date from the sales rate only. No minimum
    box: an item with no real movement is not ordered (mohamad 09-12)."""
    return _rate(s, flat) * days / 30


def shortages(today=None):
    """Items whose expected sales until the target date exceed what both
    branches hold on sale. Monthly rate = max(year / 12, last 30 days); any
    item is ordered only from its sales rate (no minimum box). Branch
    surplus covers the other branch first (transfer), the rest is ordered.
    Each row keeps each branch's own need (n_h2o / n_ph) so the staff
    exception list can drop one branch without a new sync.
    Returns [{"agent", "name", "items": [...]}] grouped by the item's agent."""
    today = today or date.today()
    tm = terms()
    tdays = {}
    items, sales, stock = _sales_stock()
    offer = _on_offer(today)
    agents = dict(agents_list())

    groups = {}
    for no in {k[0] for k in sales}:
        need = avail = 0.0
        agent = _no(items[no])
        if agent not in tdays:
            tdays[agent] = (order_target(agent, tm, today) - today).days
        days = tdays[agent]
        row = {"no": no, "name": (items[no].get("TRADE_NAME") or no).strip(), "spike": []}
        for br in ("h2o", "ph"):
            s = sales.get((no, br), {"q30": 0.0, "q365": 0.0})
            have = stock.get((no, br), 0.0)
            flat = (no, br) in offer
            n = _need(sales.get((no, br)), days, flat)
            if not flat and _spike(sales.get((no, br))):
                row["spike"].append("H2O" if br == "h2o" else "Pharmacity")
            need += n
            avail += have
            row[br] = round(have, 1)
            row[br + "_30"] = round(s["q30"], 1)
            row["n_" + br] = n
        order = need - avail
        if order < 0.5:
            continue
        row["need"] = int(order + 0.5)
        groups.setdefault(agent, []).append(row)
    out = []
    for agent, rows in groups.items():
        rows.sort(key=lambda r: r["name"].lower())
        t = order_target(agent, tm, today)
        out.append({"agent": agent, "name": agents.get(agent) or "بدون مورد", "rows": rows,
                    "target": "%d/%d" % (t.day, t.month)})
    out.sort(key=lambda g: (-len(g["rows"]), g["name"]))
    return out


NEAR_DAYS = 180     # "قريب الانتهاء" = within 6 months, as everywhere else


def supply(today=None, reqs=()):
    """Lists between the branches (agreement "مراجعة قواعد الحساب"):
    send (H2O -> Pharmacity): Pharmacity's need until the target date minus its
      stock when H2O's surplus covers it, otherwise both stocks split by sales
      rate. An item Pharmacity has not sold for 6 months is not sent again
      (it was pulled back, and goes back only after a sale there).
    back (Pharmacity -> H2O), only when H2O needs it or has none (mohamad 13-12):
      1 stagnant: not sold in Pharmacity for 6 months -> all of it;
      2 otherwise Pharmacity's surplus (stock minus its own need);
      3 expiry swap (an exchange, not a pull): Pharmacity won't sell a lot before
        it expires, H2O sells faster and holds a later lot -> Pharmacity sends the
        near lot, H2O sends the same quantity with the new date (send list).
    send also: near-expiry item finished in Pharmacity -> H2O sends its near lots.
    reqs: staff requests ((no, "h2o"|"ph", extra qty), ...) (mohamad 13-12): the
      other branch's surplus covers the request first (row marked req=True), the
      rest goes to the orders.
    new_ph: new in H2O (bought in the last weeks, no sale before 6 months)
      that never reached Pharmacity -> an alert for mohamad."""
    today = today or date.today()
    days = (target_date(today) - today).days
    items, sales, stock = _sales_stock()
    lots = _lots(items)
    offer = _on_offer(today)
    fresh = {str(d.get("MEDICINE_NO")) for d in _rows("PURCHASE_LINES")
             if str(d.get("COST_CENTER") or "0") in ("0", "")}
    send, back, new_ph = [], [], []
    # last transfer H2O -> Pharmacity per item (DIST_LAST sync); "stagnant" needs
    # no sale AND no supply there in 6 months (mohamad 13-12). Until that table
    # syncs we cannot check the supply date, so nothing is pulled as stagnant.
    dist = {str(d.get("MEDICINE_NO")): str(d.get("LAST_DATE") or "")[:10] for d in _rows("DIST_LAST")}
    six = (today - timedelta(days=180)).isoformat()

    def dleft(exp):
        return (exp - today).days if exp else 9999

    for no, it in items.items():
        ph_s, h_s = sales.get((no, "ph")), sales.get((no, "h2o"))
        ph, h2o = stock.get((no, "ph"), 0.0), stock.get((no, "h2o"), 0.0)
        if ph < 0.5 and h2o < 0.5:
            continue
        name = (it.get("TRADE_NAME") or no).strip()
        r_ph, r_h = _rate(ph_s, (no, "ph") in offer), _rate(h_s, (no, "h2o") in offer)
        stagnant = (ph_s is None or ph_s["q180"] <= 0) and bool(dist) and dist.get(no, "") < six
        base = {"no": no, "name": name, "ph": round(ph, 1), "h2o": round(h2o, 1)}
        sent = 0
        if ph_s and not stagnant:
            n_ph, n_h = _need(ph_s, days, (no, "ph") in offer), _need(h_s, days, (no, "h2o") in offer)
            want = n_ph - ph
            surplus = h2o - n_h
            if surplus < want:   # H2O can't cover it all: split both stocks by sales rate
                share = (ph + h2o) * r_ph / (r_ph + r_h) if r_ph + r_h else 0.0
                want = min(want, share - ph)
            q = int(min(want, h2o) + 0.5)
            if q >= 1:
                sent = q
                send.append(dict(base, qty=q, short=surplus < n_ph - ph, why=""))
        # Pulling back to H2O only when H2O needs it or has none (mohamad 13-12);
        # the expiry swap is an exchange, not a pull, so it stays.
        n_h = _need(h_s, days, (no, "h2o") in offer)
        pull = h2o < 0.5 or n_h - h2o >= 0.5
        if ph >= 1 and stagnant:      # no movement in Pharmacity for 6 months: all of it back
            if pull:
                back.append(dict(base, qty=int(ph), why="ما انباع آخر ٦ شهور"))
            continue
        # H2O needs it (or has none): take Pharmacity's surplus only (mohamad 13-12)
        want_h = n_h - h2o
        if pull and ph >= 1 and not sent and ph_s and ph_s["q180"] > 0:   # unsold but newly supplied: leave it
            q = int(min(want_h, ph - _need(ph_s, days, (no, "ph") in offer)) + 0.5)
            if q >= 1:
                back.append(dict(base, qty=q, why="H2O بحاجته (فائض Pharmacity)"))
                continue
        ph_lots, h_lots = lots.get((no, "ph"), []), lots.get((no, "h2o"), [])
        # finished in Pharmacity, and H2O holds near lots it will not sell before
        # they expire while Pharmacity sells faster: send only that part
        # (mohamad 15-12: Tavanic was sent whole although H2O sells it itself)
        if ph < 0.5 and r_ph > r_h and not sent:
            cum = over = 0.0
            for e, q in h_lots:
                if dleft(e) > NEAR_DAYS:
                    break
                cum += q
                over = max(over, cum - r_h * max(dleft(e), 0) / 30)
            q = int(min(over, h2o) + 0.5)
            if q >= 1:
                send.append(dict(base, qty=q, short=False, why="خلص من Pharmacity وبينتهي قريب: ابعت الباقي"))
                continue
        # 2 / 3: Pharmacity won't sell a lot before it expires, H2O sells faster
        if ph < 1 or r_h <= r_ph:
            continue
        cum = over = 0.0
        near_exp = None
        for e, q in ph_lots:
            cum += q
            extra = cum - r_ph * max(dleft(e), 0) / 30
            if extra > over:
                over, near_exp = extra, e
        over = min(over, ph)
        if over < 1:
            continue
        later_h = sum(q for e, q in h_lots if near_exp and (e is None or e > near_exp))
        if later_h >= 1:
            q = int(over + 0.5)
            back.append(dict(base, qty=q, why="تبديل صلاحية: ابعت تشغيلة %s لـH2O" % near_exp.strftime("%m/%Y")))
            need_ph = _need(ph_s, days, (no, "ph") in offer) - (ph - over)
            q2 = int(min(over, later_h, max(need_ph, 0)) + 0.5) - sent
            if q2 >= 1:
                send.append(dict(base, qty=q2, short=False, why="بدل تشغيلة %s اللي رجعت (تاريخ أحدث)" % near_exp.strftime("%m/%Y")))
    want = {}
    for no, br, add in reqs:
        want[(no, br)] = want.get((no, br), 0) + (add or 0)
    for (no, br), add in want.items():
        if no not in items:
            continue
        ob = "ph" if br == "h2o" else "h2o"
        mine, other = stock.get((no, br), 0.0), stock.get((no, ob), 0.0)
        need = max(_need(sales.get((no, br)), days, (no, br) in offer) - mine, 0) + add
        if need < 1 and mine < 1:
            need = 1                                   # asked for and none on the shelf
        spare = other - _need(sales.get((no, ob)), days, (no, ob) in offer)
        q = int(min(need, spare) + 0.5)
        lst = send if br == "ph" else back
        row = next((r for r in lst if r["no"] == no), None)
        if row is not None:
            if q > row["qty"]:
                row["qty"] = q
            row["req"] = True
            row["why"] = ((row["why"] + " · ") if row["why"] else "") + "طلب موظف"
        elif q >= 1:
            lst.append({"no": no, "name": (items[no].get("TRADE_NAME") or no).strip(), "ph": round(stock.get((no, "ph"), 0.0), 1),
                        "h2o": round(stock.get((no, "h2o"), 0.0), 1), "qty": q, "short": False, "why": "طلب موظف", "req": True})
    for no in fresh:
        h_s, it = sales.get((no, "h2o")), items.get(no)
        if not it or (no, "ph") in sales or stock.get((no, "ph"), 0) >= 0.5 or stock.get((no, "h2o"), 0) < 1:
            continue
        if h_s and h_s["q365"] - h_s["q180"] > 0.01:
            continue      # sold in H2O before the last 6 months: not new
        new_ph.append({"no": no, "name": (it.get("TRADE_NAME") or no).strip(),
                       "h2o": round(stock.get((no, "h2o"), 0), 1), "h2o_30": round(h_s["q30"], 1) if h_s else 0})
    for lst in (send, back, new_ph):
        lst.sort(key=lambda r: r["name"].lower())
    return {"send": send, "back": back, "new_ph": new_ph, "target": target_date(today)}


def excluded():
    """Staff exception list: {(medicine_no, "h2o" | "ph")}."""
    from .models import ExcludedItem
    return {(e.medicine_no, "ph" if e.branch == "Pharmacity" else "h2o") for e in ExcludedItem.query.all()}


def without_excluded(sup, excl=None, requested=()):
    """The supply lists minus excluded items (the receiving branch's
    exception blocks a send, the sending branch's blocks a return),
    unless someone requested the item."""
    excl = excluded() if excl is None else excl
    keep = lambda r, br: r["no"] in requested or (r["no"], br) not in excl
    return dict(sup, send=[r for r in sup["send"] if keep(r, "ph")],
                back=[r for r in sup["back"] if keep(r, "h2o")],
                new_ph=[r for r in sup.get("new_ph", []) if keep(r, "ph")])


def item_stock(no):
    no = str(no)
    it = next((d for (d,) in db.session.query(GalaxyRow.data).filter(
        GalaxyRow.source_table == "MEDICINE_CARD",
        GalaxyRow.data["MEDICINE_NO"].as_string() == no).limit(1)), None)
    out = {"h2o": 0.0, "ph": 0.0}
    if it is None:
        return out
    for (d,) in db.session.query(GalaxyRow.data).filter(
            GalaxyRow.source_table == "CHAIN_MED_INVENTORY",
            GalaxyRow.data["MEDICINE_NO"].as_string() == no):
        if str(d.get("MEDICINE_PLACE_CODE")) in ("1", "3"):
            br = "ph" if str(d.get("COST_CENTER") or "") == "1" else "h2o"
            out[br] += _boxes(it, d.get("QTY_TYPE"), _num(d.get("QTY")))
    return {k: round(v, 1) for k, v in out.items()}


def item_sales(no):
    """Last-30-days sales in boxes per branch for one item {"h2o", "ph"}."""
    no = str(no)
    it = next((d for (d,) in db.session.query(GalaxyRow.data).filter(
        GalaxyRow.source_table == "MEDICINE_CARD",
        GalaxyRow.data["MEDICINE_NO"].as_string() == no).limit(1)), None)
    out = {"h2o": 0.0, "ph": 0.0}
    if it is None:
        return out
    for (d,) in db.session.query(GalaxyRow.data).filter(
            GalaxyRow.source_table == "SALES_SUMMARY", GalaxyRow.data["MEDICINE_NO"].as_string() == no):
        out["ph" if str(d.get("COST_CENTER")) == "1" else "h2o"] += _boxes(it, d.get("SALES_TYPE"), _num(d.get("Q30")))
    return {k: round(v, 1) for k, v in out.items()}


def search_items(q, agent=None, limit=20):
    """Item cards whose name has every word typed (this supplier's first)."""
    words = [w.lower() for w in q.split() if w]
    if not words:
        return []
    out = []
    for d in _rows("MEDICINE_CARD"):
        nm = (d.get("TRADE_NAME") or "").strip()
        low = nm.lower()
        if all(w in low for w in words):
            out.append({"no": str(d.get("MEDICINE_NO")), "name": nm, "agent": _no(d)})
    out.sort(key=lambda x: (x["agent"] != agent, not x["name"].lower().startswith(words[0]), x["name"].lower()))
    return out[:limit]


MEDICINE_SPECS = {"1", "24", "27", "29"}     # PRODUCT_SPECIFICATION codes that are drugs


_CACHE = {}
_TRACK = threading.local()
_APP = {}       # our own tables (offers, requests, openings...) -> writes since start


@event.listens_for(Session, "do_orm_execute")
def _note_query(st):
    """While a cached() result is worked out, note which of our own tables it read;
    any write to one of our tables counts as a new version of it."""
    names = {m.local_table.name for m in st.all_mappers} - {"galaxy_rows", "sync_log", "settings"}
    if st.is_select:
        for seen in getattr(_TRACK, "stack", ()):
            seen.update("app:" + t for t in names)
    elif st.is_update or st.is_delete:
        for t in names:
            _APP[t] = _APP.get(t, 0) + 1


@event.listens_for(Session, "after_flush")
def _note_write(session, _ctx):
    for obj in list(session.new) + list(session.dirty) + list(session.deleted):
        t = getattr(obj, "__tablename__", None)
        if t:
            _APP[t] = _APP.get(t, 0) + 1


def _stamp(base, tables, vers):
    if not tables:          # read nothing we can see: any sync counts, as before
        return base + (max(vers.values(), default=None),)
    return base + tuple(_APP.get(t[4:], 0) if t.startswith("app:") else vers.get(t) for t in tables)


def _table_vers():
    """Last sync that changed each table: {table: SyncLog.id}. A run that sent no
    change (changed == 0) doesn't count, so an unchanged hourly push keeps the caches."""
    from .models import SyncLog
    q = (db.session.query(SyncLog.source_table, db.func.max(SyncLog.id))
         .filter(db.or_(SyncLog.changed.is_(None), SyncLog.changed != 0))
         .group_by(SyncLog.source_table))
    return dict(q.all())


def cached(fn, *args):
    """Result of fn(*args), recomputed only when a table it read changed (or a new day,
    or the supplier terms changed). Before 18-12 any table's sync reset every result,
    so the cheques or insurance sync made the supplier pages slow again every hour."""
    from .models import Setting
    vers = _table_vers()
    ver = db.session.get(Setting, "terms_ver")
    base = (date.today(), ver.value if ver else "")
    key = (fn.__name__, args)
    hit = _CACHE.get(key)
    if hit:
        tables = hit[1]
        if hit[0] == _stamp(base, tables, vers):
            for seen in getattr(_TRACK, "stack", ()):   # an outer cached() also depends on these
                seen.update(tables)
            return hit[2]
    seen = set()
    stack = getattr(_TRACK, "stack", None)
    if stack is None:
        stack = _TRACK.stack = []
    stack.append(seen)
    try:
        val = fn(*args)
    finally:
        stack.pop()
    tables = tuple(sorted(seen))
    _CACHE[key] = (_stamp(base, tables, vers), tables, val)
    return val


def marketing_candidates(months=6, today=None):
    """Non-medicine shelf lots (both branches) expiring within `months` that
    won't sell by themselves before expiry at the current sales rate.
    Returns (candidates, sells_alone_count)."""
    today = today or date.today()
    lo, hi = today.isoformat(), _add_months(today, months).isoformat()
    items, sales, _stock = _sales_stock()
    lots = {}
    for d in _rows("CHAIN_MED_INVENTORY"):
        exp = str(d.get("EXPIRE_DATE") or "")[:10]
        no = str(d.get("MEDICINE_NO"))
        it = items.get(no)
        if (it is None or str(it.get("PRODUCT_SPEC_CODE")) in MEDICINE_SPECS
                or str(d.get("MEDICINE_PLACE_CODE")) not in ("1", "3") or not (lo <= exp <= hi)):
            continue
        br = "ph" if str(d.get("COST_CENTER") or "") == "1" else "h2o"
        q = _boxes(it, d.get("QTY_TYPE"), _num(d.get("QTY")))
        if q > 0:
            lots[(no, br, exp)] = lots.get((no, br, exp), 0) + q
    out, alone = [], 0
    for (no, br, exp), q in lots.items():
        s = sales.get((no, br)) or {"q30": 0.0, "q365": 0.0}
        rate = max(s["q365"] / 12, s["q30"])                 # boxes per month
        left = (date.fromisoformat(exp) - today).days / 30
        if rate * left >= q:
            alone += 1
            continue
        out.append({"no": no, "name": (items[no].get("TRADE_NAME") or no).strip(),
                    "branch": "Pharmacity" if br == "ph" else "H2O", "exp": exp,
                    "expiry": exp[5:7] + "/" + exp[:4], "qty": round(q, 1),
                    "rate": round(rate, 1), "price": items[no].get("PUBLIC_PRICE")})
    out.sort(key=lambda r: (r["exp"], r["name"].lower()))
    return out, alone


# ---- Reports ------------------------------------------------------------------
def _agents_list():
    return sorted(((_no(d), _name(d)) for d in _rows("MEDICINE_AGENT")), key=lambda a: a[1])


def agents_list():
    """[(no, name)] of all suppliers; read once per sync (used on most screens)."""
    return cached(_agents_list)


def closed_returns(agent_no=None, since="", until=""):
    """Preliminary returns that became official (RETURN_FLAG 1)."""
    names = dict(agents_list())
    out = []
    for d in _rows("RETURN_DEBIT_VOUCHER_TIT"):
        dt = str(d.get("RETURN_DATE") or "")[:10]
        if str(d.get("RETURN_FLAG")) != "1" or (agent_no and _no(d) != agent_no):
            continue
        if (since and dt < since) or (until and dt > until):
            continue
        out.append({"agent": names.get(_no(d), _no(d)), "date": dt, "number": d.get("RETURN_VOU_NO"),
                    "total": _num(d.get("TOTAL_VOUCHER")),
                    "branch": "Pharmacity" if str(d.get("COST_CENTER")) == "1" else "H2O"})
    out.sort(key=lambda r: r["date"], reverse=True)
    return out


def other_counts():
    """Per agent: damaged warehouse lots (place 2) + preliminary returns still open,
    the same things the supplier page counts on its tabs, in one pass."""
    agent = {str(d.get("MEDICINE_NO")): _no(d) for d in _rows("MEDICINE_CARD")}
    lots = set()
    for d in _rows("CHAIN_MED_INVENTORY"):
        if str(d.get("MEDICINE_PLACE_CODE")) == "2" and _num(d.get("QTY")) > 0:
            no = str(d.get("MEDICINE_NO"))
            e = str(d.get("EXPIRE_DATE") or "")
            lots.add((agent.get(no), no, "" if e[:4] == "1999" else e))
    out = {}
    for a, _no_, _e in lots:
        out[a] = out.get(a, 0) + 1
    for d in _rows("RETURN_DEBIT_VOUCHER_TIT"):
        if str(d.get("RETURN_FLAG")) == "0":
            out[_no(d)] = out.get(_no(d), 0) + 1
    return out


def pending_returns(agent_no, today=None):
    """Preliminary returns still waiting for the official one; red after 60 days."""
    today = today or date.today()
    out = []
    for d in _rows("RETURN_DEBIT_VOUCHER_TIT"):
        if str(d.get("RETURN_FLAG")) != "0" or _no(d) != str(agent_no):
            continue
        dt = str(d.get("RETURN_DATE") or "")[:10]
        try:
            days = (today - date.fromisoformat(dt)).days
        except ValueError:
            days = None
        out.append({"date": dt, "days": days, "late": days is not None and days > 60,
                    "number": d.get("RETURN_VOU_NO"), "total": _num(d.get("TOTAL_VOUCHER")),
                    "branch": "Pharmacity" if str(d.get("COST_CENTER")) == "1" else "H2O"})
    out.sort(key=lambda r: r["date"], reverse=True)
    return out


def expired_warehouse(agent_no=None, today=None):
    """Expired lots in the warehouse (place 2) grouped by the item's agent."""
    now = (today or date.today()).isoformat()
    items = {str(d.get("MEDICINE_NO")): d for d in _rows("MEDICINE_CARD")}
    names = dict(agents_list())
    lots = {}
    for d in _rows("CHAIN_MED_INVENTORY"):
        e = str(d.get("EXPIRE_DATE") or "")[:10]
        q = _num(d.get("QTY"))
        it = items.get(str(d.get("MEDICINE_NO")))
        if str(d.get("MEDICINE_PLACE_CODE")) != "2" or not e or e >= now or q <= 0 or it is None:
            continue
        ag = _no(it)
        if agent_no and ag != agent_no:
            continue
        k = (ag, (it.get("TRADE_NAME") or "").strip(), e)
        lots[k] = lots.get(k, 0) + _boxes(it, d.get("QTY_TYPE"), q)
    groups = {}
    for (ag, name, e), q in lots.items():
        groups.setdefault(ag, []).append({"trade": name, "expiry": e[5:7] + "/" + e[:4], "exp": e,
                                          "qty": round(q, 1)})
    out = [{"agent": names.get(ag) or "بدون مورد", "rows": sorted(r, key=lambda x: (x["trade"].lower(), x["exp"]))}
           for ag, r in groups.items()]
    out.sort(key=lambda g: -len(g["rows"]))
    return out
