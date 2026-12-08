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
    return {"no": agent_no, "name": _name(agent),
            "payment_term": str(agent.get("PAYMENT_TERM") or "").strip(),
            "opening": op, "balance": _balance(op, moves), "statement": stmt}
