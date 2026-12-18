"""Near-expiry print sheet and offers."""
from .base import *  # noqa: F401,F403  (bp, db, flask helpers, models used everywhere)


@bp.route("/print/near-expiry")
@login_required
def print_near_expiry():
    """Monthly A4 near-expiry sheet per pharmacy (English, LTR)."""
    if current_user.role != "admin":
        abort(403)
    from datetime import date
    from .. import galaxy
    branch = request.args.get("branch", "H2O")
    if branch not in galaxy.BRANCH_CC:
        branch = "H2O"
    kind = "other" if request.args.get("kind") == "other" else "drug"
    groups = galaxy.near_expiry(branch, kind=kind)
    count = sum(len(n["rows"]) for g in groups for n in g["names"])
    return render_template("print_near_expiry.html", branch=branch, groups=groups, kind=kind,
                           count=count, today=date.today().strftime("%d/%m/%Y"))


@bp.route("/offers/save", methods=["POST"])
@login_required
def offers_save():
    """Approve ticked near-expiry candidates as offers, skip one, or end an offer."""
    if current_user.role != "admin":
        abort(403)
    from datetime import date
    from ..models import Offer
    from .. import galaxy
    f = request.form
    if f.get("end"):
        o = db.session.get(Offer, int(f["end"]))
        if o:
            o.status = "ended"
            o.ended_at = date.today()
        db.session.commit()
        return redirect(url_for("main.screen", name="PCMarketing", tab="on"))
    keys = [f["skip"]] if f.get("skip") else (f.getlist("pick") if f.get("approve") else [])
    if keys:
        cands = {(c["no"], c["branch"], c["exp"]): c for c in galaxy.cached(galaxy.marketing_candidates)[0]}
        for k in keys:
            c = cands.get(tuple(k.split("|")))
            if not c:
                continue
            db.session.add(Offer(medicine_no=c["no"], name=c["name"], branch=c["branch"], expiry=c["exp"],
                                 qty=c["qty"], pct=int(f.get("pct|" + k) or 25),
                                 status="skip" if f.get("skip") else "on"))
        db.session.commit()
        flash("انحفظ ✓ (%d)" % len(keys))
    return redirect(url_for("main.screen", name="PCMarketing"))
