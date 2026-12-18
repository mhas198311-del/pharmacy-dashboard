"""Paper invoice filing and receipts."""
from .base import *  # noqa: F401,F403  (bp, db, flask helpers, models used everywhere)


@bp.route("/filing/save", methods=["POST"])
@login_required
def filing_save():
    """Mark a paper filed / unfiled, add a receipt, or set supplier pages."""
    if current_user.role != "admin":
        abort(403)
    from datetime import date
    from .. import filing
    from ..models import FiledDoc, Receipt, Cheque, SupplierPage
    f = request.form
    back = redirect(url_for("main.screen", name="PCFiling", f=f.get("back", "")))
    try:
        act = f.get("act")
        if act == "file":
            db.session.merge(FiledDoc(kind=f["kind"], key=f["key"], by=current_user.name))
        elif act == "unfile":
            FiledDoc.query.filter_by(kind=f["kind"], key=f["key"]).delete()
        elif act == "page":
            if f.get("page", "").strip():
                if len(f["page"].strip()) > 20:
                    raise ValueError
                db.session.merge(SupplierPage(agent_no=f["agent_no"], page=f["page"].strip()))
        elif act == "auto":
            n, left = filing.auto_number(int(f["files"]), int(f["per"]))
            flash("انرقّم %d مورد%s" % (n, (" · %d ما إلهم مكان، زيد عدد الملفات أو الصفحات" % left) if left else ""))
            return redirect(url_for("main.screen", name="PCSettings", sec="fil"))
        elif act == "pages":
            saved, missing = filing.set_pages(f.get("text", ""))
            flash("انحفظ %d%s" % (saved, (" · ما لقيت: " + "، ".join(missing[:5])) if missing else ""))
        elif act == "receipt":
            import re as _re
            m = _re.search(r"(\d+)\s*$", f.get("agent_no", ""))
            no = m.group(1) if m else ""
            pay = f.get("pay", "cash")
            amount = f.get("amount", "").replace(",", "")
            day = date.fromisoformat(f.get("date") or date.today().isoformat())
            if not no:
                raise ValueError
            cid, method = None, "نقدي"
            if pay == "manual":
                c = Cheque(number=f["cheque_no"].strip(), agent_no=no, amount=float(amount),
                           due_date=date.fromisoformat(f["cheque_due"]), kind="يدوي",
                           status="مسلّم", by=current_user.name)
                db.session.add(c); db.session.flush()
                cid, method = c.id, "شيك " + c.number
            elif pay.isdigit():
                c = db.session.get(Cheque, int(pay)) or abort(404)
                c.status = "مسلّم"
                cid, method = c.id, "شيك " + c.number
                amount = amount or str(c.amount)
            db.session.add(Receipt(agent_no=no, number=f.get("number", "").strip(), date=day,
                                   amount=float(amount), method=method, cheque_id=cid,
                                   by=current_user.name))
        db.session.commit()
    except (ValueError, KeyError, DBError):   # a too-long value used to crash the page (9-12)
        db.session.rollback()
        flash("في خانة ناقصة أو غلط")
    return back
