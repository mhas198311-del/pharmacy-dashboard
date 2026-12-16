"""Cheques: print, save, Excel import, monthly obligations."""
from .base import *  # noqa: F401,F403  (bp, db, flask helpers, models used everywhere)


@bp.route("/cheques/print", methods=["GET", "POST"])
@login_required
def cheque_print():
    """Print one cheque on the bank's paper. From the cheques list (id) or a
    supplier page (agent: amount = due to pay). Everything editable first."""
    if current_user.role != "admin":
        abort(403)
    from datetime import date
    from .. import cheques, galaxy
    from ..models import Cheque, Setting
    if request.method == "POST":                      # save the printer shift (mm)
        st = db.session.get(Setting, "chq_offset") or Setting(key="chq_offset")
        st.value = "%s,%s" % (float(request.form.get("x") or 0), float(request.form.get("y") or 0))
        db.session.add(st)
        db.session.commit()
        return ("", 204)
    a = request.args
    c = db.session.get(Cheque, int(a["id"])) if a.get("id", "").isdigit() else None
    agent = c.agent_no if c else a.get("agent", "")
    names = dict(galaxy.agents_list())
    v = {"payee": a.get("payee") or (c.payee if c and c.payee else names.get(agent, "")),
         "amount": a.get("amount") or (("%.3f" % c.amount).rstrip("0").rstrip(".") if c else ""),
         "date": a.get("date") or (c.due_date.isoformat() if c else date.today().isoformat()),
         "number": a.get("number") or (c.number if c else "")}
    if not c and not a.get("amount") and agent:
        sup = galaxy.supplier_detail(agent)
        if sup and sup.get("due"):
            v["amount"] = "%.2f" % sup["due"]
    try:
        amt = float(v["amount"].replace(",", ""))
    except ValueError:
        amt = 0
    jd, fils = divmod(int(round(amt * 1000)), 1000)
    return render_template("print_cheque.html", c=c, agent=agent, v=v, amt=amt, jd=jd, fils=fils,
                           words=cheques.words(amt) if amt else "", F=cheques.FIELDS, paper=cheques.PAPER,
                           off=cheques.print_offset(), test=a.get("test") == "1")


@bp.route("/cheques/save", methods=["POST"])
@login_required
def cheque_save():
    """Add a cheque, or change one's amount / status. Also saves the bank balance."""
    if current_user.role != "admin":
        abort(403)
    from datetime import date
    from ..models import Cheque, Setting
    f = request.form
    back = redirect(url_for("main.screen", name="AdminCheques") if f.get("mobile")
                    else url_for("main.screen", name="PCCheques", status=f.get("back", "")))
    try:
        if "bank" in f:
            st = db.session.get(Setting, "bank_balance") or Setting(key="bank_balance")
            st.value = str(float(f["bank"].replace(",", "")))
            db.session.add(st)
        elif f.get("id"):
            c = db.session.get(Cheque, int(f["id"])) or abort(404)
            if f.get("amount"):
                c.amount = float(f["amount"].replace(",", ""))
            if f.get("status"):
                c.status = f["status"]
            if f.get("post") == "ask":          # ask the company; the cheque keeps its date
                c.ask_date = date.fromisoformat(f.get("to", ""))
                db.session.commit()
                return redirect(_postpone_wa(c))
            if f.get("post") == "yes" and c.ask_date:
                c.old_due, c.due_date, c.ask_date = c.old_due or c.due_date, c.ask_date, None
            if f.get("post") == "no":
                c.ask_date = None
        else:
            num = f.get("number", "").strip()
            if not num or not f.get("agent_no"):
                raise ValueError
            db.session.add(Cheque(number=num, agent_no=re.search(r"(\d+)\s*$", f["agent_no"]).group(1),
                                  amount=float(f.get("amount", "").replace(",", "")),
                                  due_date=date.fromisoformat(f.get("due", "")),
                                  kind=f.get("kind") or "مطبوع", by=current_user.name))
        db.session.commit()
    except (ValueError, AttributeError):
        db.session.rollback()
        flash("في خانة ناقصة أو غلط")
    return back


@bp.route("/cheques/import", methods=["POST"])
@login_required
def cheque_import():
    """mohamad's cheques Excel: read -> review on the cheques screen -> save on confirm."""
    if current_user.role != "admin":
        abort(403)
    import json
    from .. import cheques as chq, galaxy
    from ..models import Draft
    f = request.form
    dr = db.session.get(Draft, "cheques")
    if f.get("act") == "cancel":
        if dr:
            db.session.delete(dr)
            db.session.commit()
    elif f.get("act") == "confirm" and dr:
        d = json.loads(dr.data)
        names = {nm: f.get("n%d" % i, "").strip() for i, nm in enumerate(d["names"])}
        n = chq.apply_import(d, names, {i for i in range(len(d["obligations"])) if f.get("ob%d" % i)},
                             {i for i in range(len(d["deferred"])) if f.get("df%d" % i)}, bool(f.get("paid")),
                             current_user.name)
        db.session.delete(dr)
        db.session.commit()
        flash("انضافوا %d شيك ✓" % n)
    else:
        up = request.files.get("file")
        try:
            d = chq.read_cheques_excel(up.read())
        except Exception:
            d = None
        if not d or not d["cheques"]:
            flash("ما قدرت أقرأ الملف")
        else:
            agents = galaxy.agents_list()
            d["names"] = sorted({c["name"] for c in d["cheques"]})
            used = {}
            for r in galaxy._rows("PURCHASE_INVOICE"):
                if str(r.get("INVOICE_DATE") or "") >= "2025-06":
                    used[galaxy._no(r)] = used.get(galaxy._no(r), 0) + 1
            d["suggest"] = {nm: chq.suggest_agent(nm, agents, used) for nm in d["names"]}
            d["names"].sort(key=lambda nm: (bool(d["suggest"][nm]), nm))     # the unsure ones first
            db.session.merge(Draft(key="cheques", data=json.dumps(d, ensure_ascii=False)))
            db.session.commit()
            return redirect(url_for("main.screen", name="PCCheques", v="import"))
    return redirect(url_for("main.screen", name="PCCheques"))


@bp.route("/cheques/obligation", methods=["POST"])
@login_required
def cheque_obligation():
    """Add / delete a monthly obligation, or a deferred one (owed, not now)."""
    if current_user.role != "admin":
        abort(403)
    from datetime import date
    from ..models import Obligation
    f = request.form
    try:
        if f.get("del"):
            Obligation.query.filter_by(id=int(f["del"])).delete()
        else:
            db.session.add(Obligation(name=f["name"].strip(), amount=float(f["amount"].replace(",", "")),
                                      day=int(f.get("day") or 1), deferred=bool(f.get("deferred")),
                                      until=date.fromisoformat(f["until"]) if f.get("until") else None,
                                      note=f.get("note", "")[:200]))
        db.session.commit()
    except (ValueError, KeyError):
        db.session.rollback()
        flash("في خانة ناقصة أو غلط")
    return redirect(url_for("main.screen", name="PCCheques", v="ob"))


def _postpone_wa(c):
    """WhatsApp link with the ready postponement message to the supplier's rep."""
    from urllib.parse import quote
    from .. import galaxy
    from ..models import Setting
    name = dict(galaxy.agents_list()).get(c.agent_no, c.agent_no)
    from .. import msgs
    rep = db.session.get(Setting, "rep:" + name)
    return msgs.link(rep.value if rep else "", msgs.text("postpone", **{
        "رقم الشيك": c.number, "المبلغ": "%.2f" % c.amount, "الاستحقاق": c.due_date.strftime("%d/%m/%Y"),
        "التاريخ الجديد": c.ask_date.strftime("%d/%m/%Y"), "المورد": name}))
