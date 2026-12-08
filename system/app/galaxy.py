"""Read helpers over the pharmacy-program mirror (GalaxyRow). READ-ONLY.

Supplier balance (agreement + mohamad 08-12): the program's own balances are
not accurate, so balance = opening balance mohamad enters (with its date)
+ credit purchase invoices - official returns after that date - our payments
(payments come from our own receipts screen, not built yet).
"""
from datetime import date
from . import db
from .models import GalaxyRow, SupplierOpening

CREDIT = "3"   # PURCHASE_INVOICE.PAYMENT_TYPE: 3 = on account (1 cash, 2 cheque)


def _num(v, default=0.0):
    try:
        s = str(v).strip().replace(",", "")
        return float(s) if s not in ("", "None") else default
    except (TypeError, ValueError):
        return default


def _rows(table):
    return [d for (d,) in db.session.query(GalaxyRow.data)
            .filter(GalaxyRow.source_table == table).all()]


def _no(d):
    return str(d.get("MED_AGENT_NO") or "").strip()


def _name(d):
    return (d.get("MED_AGENT_NAME_A") or d.get("MED_AGENT_NAME") or "").strip()


def _moves(agent_no=None):
    """Statement lines per supplier: credit invoices (debit) and official
    returns (credit). {agent_no: [line, ...]} sorted by date."""
    out = {}
    for d in _rows("PURCHASE_INVOICE"):
        no = _no(d)
        if (agent_no and no != agent_no) or str(d.get("PAYMENT_TYPE")) != CREDIT:
            continue
        out.setdefault(no, []).append({
            "date": str(d.get("INVOICE_DATE") or ""), "desc": "فاتورة شراء",
            "number": str(d.get("INVOICE_NO") or ""),
            "debit": _num(d.get("TOTAL_INVOICE")), "credit": 0.0})
    for d in _rows("RETURN_INVOICE"):
        no = _no(d)
        if agent_no and no != agent_no:
            continue
        out.setdefault(no, []).append({
            "date": str(d.get("RETURN_DATE") or ""), "desc": "مرتجع رسمي",
            "number": str(d.get("RETURN_INVOICE_NO") or d.get("SERIAL_NO") or ""),
            "debit": 0.0, "credit": _num(d.get("INVOICE_VALUE"))})
    for v in out.values():
        v.sort(key=lambda m: m["date"])
    return out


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
    for d in _rows("MEDICINE_AGENT"):
        no = _no(d)
        if not no:
            continue
        mv = moves.get(no, [])
        out.append({"no": no, "name": _name(d) or ("مورد " + no),
                    "balance": _balance(openings.get(no), mv),
                    "last": mv[-1]["date"] if mv else ""})
    out.sort(key=lambda s: s["last"], reverse=True)
    return out


def supplier_detail(agent_no, since=None):
    """One supplier with its statement from `since` (default: start of last
    month), opening line first and a running balance."""
    agent_no = str(agent_no).strip()
    agent = next((d for d in _rows("MEDICINE_AGENT") if _no(d) == agent_no), None)
    if agent is None:
        return None
    op = db.session.get(SupplierOpening, agent_no)
    moves = _moves(agent_no).get(agent_no, [])
    if since is None:
        t = date.today()
        since = date(t.year - (t.month == 1), (t.month - 2) % 12 + 1, 1)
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
    pending = [d for d in _rows("RETURN_DEBIT_VOUCHER_TIT")
               if _no(d) == agent_no and str(d.get("RETURN_FLAG")) == "0"]
    return {"no": agent_no, "name": _name(agent),
            "pending_returns": len(pending),
            "pending_value": round(sum(_num(d.get("TOTAL_VOUCHER")) for d in pending), 3),
            "payment_term": str(agent.get("PAYMENT_TERM") or "").strip(),
            "opening": op, "balance": _balance(op, moves), "statement": stmt}


# ---- Near-expiry sheet ------------------------------------------------------
BRANCH_CC = {"H2O": ("0", ""), "Pharmacity": ("1",)}   # empty centre = H2O (assumed 08-12)


def _add_months(d, n):
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, min(d.day, 28))


def near_expiry(branch="H2O", months=6, today=None):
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
        place = str(d.get("MEDICINE_PLACE_CODE"))
        if place == "2":
            k = (no, e)
            wh[k] = wh.get(k, 0) + q
        if e and e <= hi:
            col = "wh" if place == "2" else (
                "ph" if str(d.get("COST_CENTER") or "") == "1" else "h2o")
            r = exp.setdefault((no, e), {"h2o": 0, "ph": 0, "wh": 0})
            r[col] += q
    fmt = lambda e: (e[5:7] + "/" + e[:4]) if e else ""
    warehouse = sorted(({"trade": mine[n], "expiry": fmt(e), "qty": q,
                         "expired": bool(e) and e < now, "exp": e}
                        for (n, e), q in wh.items()), key=lambda r: (r["exp"], r["trade"]))
    expiring = sorted((dict(v, trade=mine[n], expiry=fmt(e), expired=e < now, exp=e)
                       for (n, e), v in exp.items()), key=lambda r: (r["exp"], r["trade"]))
    return warehouse, expiring
