"""Insurance claims, payments and insurance settings."""
from .base import *  # noqa: F401,F403  (bp, db, flask helpers, models used everywhere)


@bp.route("/insurance/save", methods=["POST"])
@login_required
def ins_save():
    if current_user.role != "admin":
        abort(403)
    from datetime import date
    from .. import insurance as ins
    f = request.form
    c = f.get("c", "")
    if f.get("act") == "pay":
        try:
            left = ins.add_payment(c, float(f["amount"].replace(",", "")), date.fromisoformat(f["day"]),
                                   f.get("note", ""), current_user.name, allocate=False)
            flash("انحفظت ✓ · بتستنى تفاصيلها على الكمبيوتر" if f.get("back") == "AdminInsurance"
                  else "انحفظت ✓ · ارفع ملف تفاصيلها")
        except (ValueError, KeyError):
            flash("تأكد من القيمة والتاريخ")
        if f.get("back") == "AdminInsurance":
            return redirect(url_for("main.screen", name="AdminInsurance", c=c, t="pays"))
        return redirect(url_for("main.screen", name="PCInsurance", tab="pay", c=c))
    if f.get("act") in ("detail", "confirm", "cancel"):   # company detail file: propose, review, confirm
        pid = int(f["id"])
        if ins.paid_full(pid):
            flash("الدفعة انطابقت، ما بتنعدل")
        elif f["act"] == "cancel":
            ins.cancel_detail(pid)
        elif f["act"] == "confirm":
            picks = {int(k[1:]): (f.get("m%s" % k[1:]) or "").strip() or v for k, v in f.items() if k[0] == "p" and k[1:].isdigit()}
            r = ins.confirm_detail(pid, picks)
            if r:
                flash("انطابق %d نموذج بـ %.3f" % (r["matched"], r["matched_net"]) +
                      (" · %d سطر بدون نموذج" % len(r["missing"]) if r["missing"] else " ✓"))
        else:
            up = request.files.get("file")
            try:
                ok = up and up.filename and ins.propose_detail(pid, up.filename, up.read())
            except Exception:                  # an unknown layout must not break the screen
                db.session.rollback()
                ok = None
            flash("راجع المطابقة وأكّد" if ok else "ما قدرت أقرأ الملف")
        return redirect(url_for("main.screen", name="PCInsurance", tab="pay", c=c, d=pid))
    if f.get("act") == "editpay":      # only a payment not matched yet (nothing put against forms)
        from ..models import InsPayment, InsAlloc
        p = db.session.get(InsPayment, int(f["id"]))
        if p and not ins.paid_full(p.id):
            try:
                p.amount, p.day = float(f["amount"].replace(",", "")), date.fromisoformat(f["day"])
                db.session.commit()
                flash("انعدلت ✓")
            except (ValueError, KeyError):
                flash("تأكد من القيمة والتاريخ")
        return redirect(url_for("main.screen", name="AdminInsurance", c=c, t="pays"))
    if f.get("act") == "delpay":
        from ..models import InsAlloc
        if ins.paid_full(int(f["id"])):   # matched: locked (mohamad 12-12)
            flash("الدفعة انطابقت، ما بتنحذف")
        else:
            ins.delete_payment(int(f["id"]))
        if f.get("back") == "AdminInsurance":
            return redirect(url_for("main.screen", name="AdminInsurance", c=c, t="pays"))
        return redirect(url_for("main.screen", name="PCInsurance", tab="pay", c=c))
    ins.set_state(f["form"], f.get("state", ""), current_user.name)
    return redirect(url_for("main.screen", name="PCInsurance", c=c, m=f.get("m", "")))


def _ins_late():
    from .. import insurance
    return insurance.late_count()


@bp.route("/settings/ins", methods=["POST"])
@login_required
def settings_ins():
    """Insurance settings: service fee % and the matching method per company."""
    if current_user.role != "admin":
        abort(403)
    from ..models import Setting
    f = request.form
    if "service" in f:
        try:
            v = float(f["service"])
            if not 0 <= v < 50:
                raise ValueError
            db.session.merge(Setting(key="ins_service", value=str(v)))
        except ValueError:
            flash("النسبة لازم تكون رقم بين 0 و 50")
    if f.get("comp") and f.get("match") in ("form", "member"):
        db.session.merge(Setting(key="ins_match:%s" % f["comp"][:40], value=f["match"]))
    db.session.commit()
    return redirect(url_for("main.screen", name="PCSettings", sec="ins"))
