"""Insurance accounts (agreement: قسم حسابات التأمين).
Required from the company per form = total - 6% service fee (on the full
price) - the patient's participation. Payments are entered here and put
against forms oldest first; a short-paid form gets objection or skip."""
from datetime import date
from . import db
from .galaxy import _rows, _num
from .models import GalaxyRow, InsPayment, InsAlloc, InsFormState, Setting

SERVICE = 0.06
PART_COL = "REMAIN_VALUE"              # patient participation (matches the old Excel files, checked 09-12)
LATE_DAYS = 60
START = "2026-01-01"                   # claims before this are left out (mohamad 09-12)


def is_claim(d):
    """A real claim: has a form or card number and the company pays part of it.
    Galaxy also tags plain cash sales with a company (no form, nothing covered)."""
    if str(d.get("SALES_DATE") or "")[:10] < START:
        return False
    return bool(str(d.get("MEDICINE_FORM_NO") or "").strip() or str(d.get("CARD_NO") or "").strip()) \
        and _num(d.get("TOTAL_DISCOUNT")) > 0


def companies():
    return {str(d.get("INSURANCE_COMP_CODE")): (d.get("INSURANCE_COMP_NAME_A") or d.get("INSURANCE_COMP_NAME") or "").strip()
            for d in _rows("INSURANCE_COMP_DEFINITION")}


def beneficiaries():
    return {str(d.get("BENIF_COMP_NO")): {"name": (d.get("BENIF_COMP_NAME_A") or d.get("BENIF_COMP_NAME") or "").strip(),
                                          "comp": str(d.get("INSURANCE_COMP_CODE"))}
            for d in _rows("BENIFICIARY_COMP_DEFINITION")}


def service():
    """Service fee share (settings; default 6%)."""
    st = db.session.get(Setting, "ins_service")
    try:
        return float(st.value) / 100 if st and st.value else SERVICE
    except ValueError:
        return SERVICE


def match_method(comp):
    """How the company's payment details are matched to our forms:
    "form" = by form number (same numbers as the program), "member" = by
    member card + visit date + amount (mohamad picks when several fit)."""
    st = db.session.get(Setting, "ins_match:%s" % comp)
    return st.value if st and st.value in ("form", "member") else "form"


def forms(comp=None, benif=None):
    """All insurance forms (newest sync), with required / paid / remaining.
    The full list is built once per request: the phone insurance screen asks
    for a dozen companies, and scanning ~25k forms for each one ran past the
    server's 30-second limit (9-12)."""
    from flask import g, has_request_context
    if has_request_context():
        allf = g.get("_ins_forms")
        if allf is None:
            allf = g._ins_forms = _all_forms()
    else:
        allf = _all_forms()
    return [f for f in allf if (not comp or f["comp"] == comp) and (not benif or f["benif"] == benif)]


def forget_forms():
    """Drop the per-request list after paid amounts or states change."""
    from flask import g, has_request_context
    if has_request_context():
        g.pop("_ins_forms", None)


def _all_forms():
    bens = beneficiaries()
    fee = service()
    paid = dict(db.session.query(InsAlloc.form, db.func.sum(InsAlloc.amount)).group_by(InsAlloc.form).all())
    states = {s.form: s.state for s in InsFormState.query.all()}
    out = []
    for key, d in db.session.query(GalaxyRow.row_key, GalaxyRow.data).filter(
            GalaxyRow.source_table == "INSURANCE_FORMS"):
        if not is_claim(d):
            continue
        b = str(d.get("BENIF_COMP_NO"))
        c = bens.get(b, {}).get("comp", "")
        total = _num(d.get("TOTAL_INVOICE"))
        part = _num(d.get(PART_COL))
        req = round(total * (1 - fee) - part, 3)
        p = round(paid.get(key) or 0, 3)
        dt = str(d.get("SALES_DATE") or "")[:10]
        out.append({"key": key, "no": d.get("MEDICINE_FORM_NO") or "", "date": dt, "month": dt[:7],
                    "card": d.get("CARD_NO") or "", "patient": (d.get("PATIENT_NAME") or "").strip(),
                    "type": d.get("BENIF_TYPE") or "", "total": total, "part": part, "required": req,
                    "paid": p, "remaining": round(req - p, 3), "state": states.get(key, ""),
                    "benif": b, "benif_name": bens.get(b, {}).get("name", b), "comp": c})
    out.sort(key=lambda f: (f["date"], str(f["no"])))
    return out


def summary(comp, benif=None):
    fs = forms(comp, benif)
    months = {}
    for f in fs:
        m = months.setdefault(f["month"], {"month": f["month"], "required": 0.0, "paid": 0.0, "rows": []})
        m["required"] += f["required"]
        m["paid"] += f["paid"]
        m["rows"].append(f)
    today = date.today().isoformat()
    for m in months.values():
        open_rows = [f for f in m["rows"] if f["state"] != "skip"]
        m["remaining"] = round(sum(f["remaining"] for f in open_rows), 3)
        m["late"] = m["remaining"] > 1 and _days(m["month"] + "-28", today) > LATE_DAYS
    pays = InsPayment.query.filter_by(comp=comp).order_by(InsPayment.day.desc()).all() if comp else []
    used = dict(db.session.query(InsAlloc.payment_id, db.func.sum(InsAlloc.amount)).group_by(InsAlloc.payment_id).all())
    unalloc = round(sum(p.amount - (used.get(p.id) or 0) for p in pays), 3)
    ms = sorted(months.values(), key=lambda m: m["month"], reverse=True)
    return {"months": ms, "remaining": round(sum(m["remaining"] for m in ms), 3), "unalloc": unalloc,
            "late": sum(1 for m in ms if m["late"]), "objections": sum(1 for f in fs if f["state"] == "objection"),
            "payments": pays, "used": used}


def _days(a, b):
    try:
        return (date.fromisoformat(b) - date.fromisoformat(a)).days
    except ValueError:
        return 0


def add_payment(comp, amount, day, note, by, allocate=True):
    """Save a transfer and put it against the company's open forms, oldest first.
    From the phone (allocate=False) it waits for its details on the PC: nothing
    counts as paid until the visits are matched (mohamad 12-12)."""
    p = InsPayment(comp=comp, amount=amount, day=day, note=note, by=by)
    db.session.add(p)
    db.session.flush()
    if not allocate:
        db.session.commit()
        return amount
    left = amount
    for f in forms(comp):
        if left <= 0.0005:
            break
        if f["state"] == "skip" or f["remaining"] <= 0.0005:
            continue
        a = round(min(left, f["remaining"]), 3)
        db.session.add(InsAlloc(payment_id=p.id, form=f["key"], amount=a, day=day))
        left -= a
    db.session.commit()
    forget_forms()
    return round(left, 3)


def delete_payment(pid):
    InsAlloc.query.filter_by(payment_id=pid).delete()
    InsPayment.query.filter_by(id=pid).delete()
    db.session.commit()
    forget_forms()


def set_state(form, state, by):
    s = db.session.get(InsFormState, form)
    if not state:
        if s:
            db.session.delete(s)
    else:
        s = s or InsFormState(form=form)
        s.state, s.by = state, by
        db.session.add(s)
    db.session.commit()
    forget_forms()


def import_old_paid():
    """One-time: payments already recorded in the old per-company Excel files."""
    import csv
    import os
    if InsAlloc.query.filter(InsAlloc.payment_id.is_(None)).first():
        return 0
    keys = {}
    for key, d in db.session.query(GalaxyRow.row_key, GalaxyRow.data).filter(
            GalaxyRow.source_table == "INSURANCE_FORMS"):
        keys[(str(d.get("MEDICINE_FORM_NO") or "").strip(), str(d.get("SALES_DATE") or "")[:10])] = key
    if not keys:
        return 0
    n = 0
    path = os.path.join(os.path.dirname(__file__), "data", "ins_paid.csv")
    for r in csv.DictReader(open(path, encoding="utf-8")):
        k = keys.get((r["form_no"], r["date"]))
        if k:
            try:
                day = date.fromisoformat(r["pay_date"]) if r["pay_date"] else None
            except ValueError:
                day = None
            db.session.add(InsAlloc(payment_id=None, form=k, amount=float(r["paid"]), day=day))
            n += 1
    db.session.commit()
    return n


def late_count():
    """How many company-months are unpaid (> 1 JD left) after two months — one pass."""
    today = date.today().isoformat()
    left = {}
    for f in forms():
        if f["state"] != "skip":
            k = (f["comp"], f["month"])
            left[k] = left.get(k, 0) + f["remaining"]
    return sum(1 for (c, m), v in left.items() if v > 1 and _days(m + "-28", today) > LATE_DAYS)
