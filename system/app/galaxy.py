"""Read helpers over the Galaxy mirror (GalaxyRow).

Everything here is READ-ONLY over the synced snapshot. Each function returns
plain dicts/lists so routes and tests stay simple. Numbers in the mirror are
stored as strings (CSV import), so we parse defensively.
"""
from . import db
from .models import GalaxyRow


def _num(v, default=0.0):
    try:
        s = str(v).strip().replace(",", "")
        return float(s) if s not in ("", "None") else default
    except (TypeError, ValueError):
        return default


def _rows(table):
    """All data dicts for one mirror table."""
    return [d for (d,) in db.session.query(GalaxyRow.data)
            .filter(GalaxyRow.source_table == table).all()]


def _sellable(place):
    """Sellable places: 1 = shelf, 3 = loft. 2 = warehouse (not sellable)."""
    return str(place) in ("1", "3")


def item_agent_counts(cost_center=None):
    """How many of our items each supplier (agent) has. {agent_no: count}."""
    counts = {}
    for d in _rows("MEDICINE_CARD"):
        a = str(d.get("MED_AGENT_NO") or "").strip()
        if a:
            counts[a] = counts.get(a, 0) + 1
    return counts


def suppliers(cost_center="0"):
    """Supplier list with current balance and item count, name-sorted.
    cost_center None = all centres combined."""
    balances = {}
    for d in _rows("MED_AGENT_COST_BALANCE"):
        if cost_center is not None and str(d.get("COST_CENTER")) != str(cost_center):
            continue
        no = str(d.get("MED_AGENT_NO") or "").strip()
        balances[no] = balances.get(no, 0.0) + _num(d.get("CURRENT_BALANCE"))
    counts = item_agent_counts()
    out = []
    for d in _rows("MEDICINE_AGENT"):
        no = str(d.get("MED_AGENT_NO") or "").strip()
        if not no:
            continue
        name = (d.get("MED_AGENT_NAME_A") or d.get("MED_AGENT_NAME") or "").strip()
        out.append({
            "no": no,
            "name": name or ("وكيل " + no),
            "balance": round(balances.get(no, 0.0), 3),
            "items": counts.get(no, 0),
        })
    out.sort(key=lambda s: (-s["balance"], s["name"]))
    return out


def supplier_detail(agent_no, cost_center="0"):
    """One supplier: header fields + a statement built from opening balance and
    purchase invoices (debit). Returns None if the agent is unknown.
    Rep (مندوب) name/number are NOT taken from the pharmacy program — its card
    numbers are old (agreement 03-12); reps are added in the app instead."""
    agent_no = str(agent_no).strip()
    agent = next((d for d in _rows("MEDICINE_AGENT")
                  if str(d.get("MED_AGENT_NO") or "").strip() == agent_no), None)
    if agent is None:
        return None
    bal = next((d for d in _rows("MED_AGENT_COST_BALANCE")
                if str(d.get("MED_AGENT_NO") or "").strip() == agent_no
                and str(d.get("COST_CENTER")) == str(cost_center)), None)
    opening = _num(bal.get("FIRST_BALANCE")) if bal else 0.0
    current = _num(bal.get("CURRENT_BALANCE")) if bal else 0.0

    invs = [d for d in _rows("PURCHASE_INVOICE")
            if str(d.get("MED_AGENT_NO") or "").strip() == agent_no
            and (cost_center is None or str(d.get("COST_CENTER")) == str(cost_center))]
    invs.sort(key=lambda d: str(d.get("INVOICE_DATE") or ""))
    statement = [{"date": "", "desc": "رصيد أول المدة", "number": "",
                  "debit": None, "credit": None, "balance": round(opening, 3)}]
    running = opening
    for d in invs:
        total = _num(d.get("TOTAL_INVOICE"))
        running += total
        statement.append({
            "date": str(d.get("INVOICE_DATE") or ""),
            "desc": "فاتورة شراء",
            "number": str(d.get("INVOICE_NO") or ""),
            "debit": round(total, 3),
            "credit": None,
            "balance": round(running, 3),
        })
    return {
        "no": agent_no,
        "name": (agent.get("MED_AGENT_NAME_A") or agent.get("MED_AGENT_NAME") or "").strip(),
        "payment_term": str(agent.get("PAYMENT_TERM") or "").strip(),
        "balance": round(current, 3),
        "invoices": len(invs),
        "statement": statement,
    }
