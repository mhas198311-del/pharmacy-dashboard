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
    _LATE.clear()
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


def paid_full(pid):
    """A payment whose details were uploaded and all of it matched (✓): locked."""
    p = db.session.get(InsPayment, pid)
    used = db.session.query(db.func.sum(InsAlloc.amount)).filter(InsAlloc.payment_id == pid).scalar() or 0
    return bool(p) and used >= p.amount - 1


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


_LATE = {}


def late_count():
    """How many company-months are unpaid (> 1 JD left) after two months — one pass.
    Only a count on the home screen: kept 10 minutes (all ~25k forms took seconds each time)."""
    import time
    if _LATE.get("t", 0) > time.time() - 600:
        return _LATE["n"]
    _LATE.update(n=_late_count(), t=time.time())
    return _LATE["n"]


def _late_count():
    today = date.today().isoformat()
    left = {}
    for f in forms():
        if f["state"] != "skip":
            k = (f["comp"], f["month"])
            left[k] = left.get(k, 0) + f["remaining"]
    return sum(1 for (c, m), v in left.items() if v > 1 and _days(m + "-28", today) > LATE_DAYS)


# ---- payment details from the company (Excel or MEDEXA PDF) -> matched forms ----

def _d(v):
    """dd/mm/yyyy (or an Excel date) -> yyyy-mm-dd."""
    v = str(v or "").strip()
    try:
        d, m, y = v[:10].split("/")
        return "%04d-%02d-%02d" % (int(y), int(m), int(d))
    except ValueError:
        return v[:10]


def _digits(v):
    v = str(v or "").strip()
    return v[:-2] if v.endswith(".0") else v


def _read_excel(name, data):
    if name.lower().endswith(".xls"):
        import xlrd
        sh = xlrd.open_workbook(file_contents=data).sheet_by_index(0)
        rows = [sh.row_values(i) for i in range(sh.nrows)]
    else:
        import io, openpyxl
        rows = [list(r) for r in openpyxl.load_workbook(io.BytesIO(data), data_only=True).active.iter_rows(values_only=True)]
    hi = next((i for i, r in enumerate(rows) if any("card" in str(c).lower() for c in r)), None)
    if hi is None:
        return []
    h = [str(c or "").strip().lower() for c in rows[hi]]

    def col(*keys):
        return next((i for i, c in enumerate(h) if any(k in c for k in keys)), None)
    cc, cd, cl, cn, cf = col("card"), col("visit", "date of"), col("claimed"), col("net"), col("claim number", "claim no")
    out = []
    for r in rows[hi + 1:]:
        if cc is None or not str(r[cc] or "").strip():
            continue
        out.append({"card": _digits(r[cc]), "date": _d(r[cd]) if cd is not None else "",
                    "claimed": _num(r[cl]) if cl is not None else 0, "net": _num(r[cn]) if cn is not None else 0,
                    "form": "", "ref": _digits(r[cf]) if cf is not None else "", "name": str(r[col("member", "insured") or 0] or "")})
    return [{"total": round(sum(x["net"] for x in out), 3), "lines": out}]


def _read_pdf(data):
    """MEDEXA 'Payments Issues': one block per issue, a claim row starts with its date;
    the claim number's digits sit under its prefix on the next line."""
    import re, fitz
    issues, cur, cols = [], None, None
    for page in fitz.open(stream=data, filetype="pdf"):
        ws = page.get_text("words")
        heads = [w for w in ws if w[4] in ("Claimed", "Batch", "Payable")]
        nets = [w for w in ws if w[4] == "Net"]
        txt = page.get_text()
        if "Subscriber" in txt and heads:
            cur = {"lines": [], "total": 0.0}
            issues.append(cur)
            x = {w[4]: (w[0] + w[2]) / 2 for w in heads}
            cols = {"batch": x.get("Batch"), "claimed": x.get("Claimed"), "net": max((w[0] + w[2]) / 2 for w in nets)}
        if cur is None or not cols:
            continue
        dates = sorted((w for w in ws if re.fullmatch(r"\d\d/\d\d/\d{4}", w[4]) and w[0] < 80), key=lambda w: w[1])
        for i, dw in enumerate(dates):
            top, bot = dw[1] - 6, (dates[i + 1][1] - 6) if i + 1 < len(dates) else dw[3] + 16
            band = [w for w in ws if top <= w[1] < bot]
            if any(w[4] in ("Total", "Payment") for w in band):
                bot = min(w[1] for w in band if w[4] in ("Total", "Payment")) - 1
                band = [w for w in band if w[1] < bot]
            nums = [w for w in band if re.fullmatch(r"[\d,]+\.\d+", w[4])]

            def near(cx):
                c = [w for w in nums if abs((w[0] + w[2]) / 2 - cx) < 45] if cx else []
                return _num(min(c, key=lambda w: abs((w[0] + w[2]) / 2 - cx))[4]) if c else 0
            bx = cols["batch"] or 0
            form = [w[4] for w in band if re.fullmatch(r"\d{5,9}", w[4]) and abs((w[0] + w[2]) / 2 - bx) > 25]
            ln = {"date": _d(dw[4]), "form": form[0] if form else "", "card": "",
                  "claimed": near(cols["claimed"]), "net": near(cols["net"]), "name": ""}
            if ln["form"] and ln["claimed"] > 0:          # skips the issue header / footer dates
                cur["lines"].append(ln)
    for it in issues:
        it["total"] = round(sum(x["net"] for x in it["lines"]), 3)
    return issues


def read_detail(name, data):
    return _read_pdf(data) if name.lower().endswith(".pdf") else _read_excel(name, data)


def propose_detail(pid, name, data):
    """Read the company's file and suggest a form for every line. Nothing is
    paid yet: mohamad reviews, changes any line, then confirms (12-12)."""
    import json
    p = db.session.get(InsPayment, pid)
    issues = read_detail(name, data)
    if not issues:
        return None
    issue = min(issues, key=lambda it: abs(it["total"] - p.amount))   # a PDF can hold several transfers
    if abs(issue["total"] - p.amount) > max(2, p.amount * 0.02):
        issue = {"total": round(sum(it["total"] for it in issues), 3), "lines": [l for it in issues for l in it["lines"]]}
    allf = forms()
    by_no = {str(f["no"]).strip(): f for f in allf if str(f["no"]).strip()}
    by_card = {}
    for f in allf:
        by_card.setdefault(str(f["card"]).strip(), []).append(f)
    taken, lines = set(), []
    for l in sorted(issue["lines"], key=lambda l: (l["date"], -l["claimed"])):
        f, near = (by_no.get(l["form"]) if l["form"] else None), []
        if l["card"]:
            near = sorted((x for x in by_card.get(l["card"], []) if abs(_days(x["date"], l["date"])) <= 10),
                          key=lambda x: (abs(_days(x["date"], l["date"])), abs(x["total"] - l["claimed"])))
            near3 = [x for x in near if abs(_days(x["date"], l["date"])) <= 3]
            # same visit and amount first, then same amount a day or two apart (sale entered late),
            # then the card's nearest visit (the company sometimes splits one form into lines)
            f = f or next((x for x in near3 if x["key"] not in taken and x["date"] == l["date"] and abs(x["total"] - l["claimed"]) < 0.02), None) \
                or next((x for x in near3 if x["key"] not in taken and abs(x["total"] - l["claimed"]) < 0.02), None) \
                or (near3[0] if near3 else None)
        if f:
            taken.add(f["key"])
        opts = ([f] if f else []) + [x for x in near if not f or x["key"] != f["key"]][:5]
        lines.append(dict(l, pick=f["key"] if f else "",
                          opts=[{"key": x["key"], "no": x["no"], "date": x["date"], "patient": x["patient"],
                                 "total": x["total"], "required": x["required"]} for x in opts]))
    p.detail = json.dumps({"state": "draft", "file": name, "total": issue["total"], "lines": lines}, ensure_ascii=False)
    db.session.commit()
    return lines


def confirm_detail(pid, picks):
    """picks: line index -> form key, or a typed form number, or "" (no form)."""
    import json
    p = db.session.get(InsPayment, pid)
    d = json.loads(p.detail or "{}")
    if d.get("state") != "draft":
        return None
    allf = {f["key"]: f for f in forms()}
    by_no = {str(f["no"]).strip(): f for f in allf.values() if str(f["no"]).strip()}
    InsAlloc.query.filter_by(payment_id=pid).delete()
    got, missing = {}, []
    for i, l in enumerate(d["lines"]):
        v = (picks.get(i, l["pick"]) or "").strip()
        f = allf.get(v) or by_no.get(v)
        if f:
            got.setdefault(f["key"], [f, 0.0])[1] += l["net"]
        else:
            missing.append({k: l[k] for k in ("date", "form", "card", "name", "claimed", "net")})
    matched = []
    for f, net in got.values():
        db.session.add(InsAlloc(payment_id=pid, form=f["key"], amount=round(net, 3), day=p.day))
        matched.append({"form": f["no"], "date": f["date"], "patient": f["patient"], "net": round(net, 3),
                        "short": round(f["required"] - net, 3)})
    p.detail = json.dumps({"state": "done", "file": d["file"], "total": d["total"], "matched": len(matched),
                           "matched_net": round(sum(m["net"] for m in matched), 3),
                           "short": [m for m in matched if m["short"] > 0.05], "missing": missing}, ensure_ascii=False)
    db.session.commit()
    forget_forms()
    return json.loads(p.detail)


def cancel_detail(pid):
    p = db.session.get(InsPayment, pid)
    if p and '"state": "draft"' in (p.detail or ""):
        p.detail = None
        db.session.commit()
