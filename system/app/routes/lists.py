"""Warehouse price lists (PDF upload) and matching decisions."""
from .base import *  # noqa: F401,F403  (bp, db, flask helpers, models used everywhere)


@bp.route("/lists/upload", methods=["POST"])
@login_required
def lists_upload():
    if current_user.role != "admin":
        abort(403)
    from .. import matching
    done = []
    for f in request.files.getlist("files"):
        if not f.filename:
            continue
        try:
            wh, n = matching.save_list(f.read(), f.filename, matching.resolve_wh(request.form.get("wh")), current_user.name)
            done.append("%s: %d صنف" % (wh, n))
        except matching.NeedTemplate as e:
            flash("%s: حدد الأعمدة لهالمستودع (شكل الملف جديد أو تغيّر)" % e)
            return redirect(url_for("main.screen", name="PCLists", tpl=str(e)))
        except Exception as e:   # bad/unknown file: tell him, keep the others
            db.session.rollback()
            done.append("%s: %s" % (f.filename, e))
    flash(" · ".join(done) or "ما اخترت ملف")
    warm_later(current_app._get_current_object(), wait=1)
    return redirect(url_for("main.screen", name="PCLists"))


@bp.route("/lists/reread", methods=["POST"])
@login_required
def lists_reread():
    """Read every current list again from its saved text (after a reader fix)."""
    if current_user.role != "admin":
        abort(403)
    from .. import matching
    flash("انقرت %d قوائم من جديد" % matching.reread_all())
    warm_later(current_app._get_current_object(), wait=1)
    return redirect(url_for("main.screen", name="PCLists"))


@bp.route("/lists/wh", methods=["POST"])
@login_required
def lists_wh():
    """Add a warehouse, switch it on/off, or link it to its supplier in the program."""
    if current_user.role != "admin":
        abort(403)
    from .. import matching
    from ..models import Warehouse
    f = request.form
    name = (f.get("name") or "").strip()[:40]
    if not name:
        return redirect(url_for("main.screen", name="PCLists"))
    matching.warehouses(active_only=False)
    w = db.session.get(Warehouse, name) or Warehouse(name=name, active=True)
    if "active" in f:
        w.active = f["active"] == "1"
    if "agent_no" in f:
        w.agent_no = f["agent_no"] or None
    if "show_sent" in f:                   # item info shown on the phone
        w.show = ",".join(f.getlist("show"))[:200]
    if "agent" in f:                       # typed supplier name (search box)
        from .. import galaxy
        t = f["agent"].strip()
        hit = next((no for no, n in galaxy.agents_list() if n == t), None)
        if hit or not t:                   # half-typed name: keep what was there
            w.agent_no = hit
    db.session.add(w)
    db.session.commit()
    matching._CACHE.clear()
    return redirect(url_for("main.screen", name="PCLists"))


@bp.route("/lists/template", methods=["POST"])
@login_required
def lists_template():
    """Save a warehouse's column template and re-read its last uploaded file."""
    if current_user.role != "admin":
        abort(403)
    import json
    from .. import matching
    from ..models import Warehouse, PriceList
    f = request.form
    wh = f.get("wh", "")
    from ..pricelists import CUT_FIELDS, WAREHOUSES
    w = db.session.get(Warehouse, wh) or abort(404)
    cuts = {}
    for k, _t, _c in CUT_FIELDS:            # "x0,x1" limits marked with the mouse on the PDF page
        try:
            p = [round(float(x), 1) for x in (f.get("cut_" + k) or "").split(",")]
        except ValueError:
            continue
        if len(p) == 2 and p[0] < p[1]:
            cuts[k] = p
    if f.get("reset") and wh in WAREHOUSES:
        w.tpl = None                        # back to the built-in reader
    elif "name" not in cuts or "price" not in cuts:
        flash("لازم تحدد حدود الاسم والسعر عالأقل")
        return redirect(url_for("main.screen", name="PCLists", tpl=wh))
    else:
        w.tpl = json.dumps({"xcuts": cuts})
    db.session.commit()
    pl = PriceList.query.filter_by(wh=wh).filter(PriceList.raw.isnot(None)).order_by(PriceList.at.desc()).first()
    if pl:
        try:
            _wh, n = matching.save_list(None, pl.filename or wh, wh, current_user.name, raw=pl.raw)
            flash("%s: انقرا %d صنف ✓" % (wh, n))
        except Exception as e:
            db.session.rollback()
            flash("%s: لسا ما انقرا، جرّب تعيين ثاني (%s)" % (wh, e))
            return redirect(url_for("main.screen", name="PCLists", tpl=wh))
    return redirect(url_for("main.screen", name="PCLists"))


@bp.route("/lists/page/<wh>")
@login_required
def lists_page(wh):
    """A page of the warehouse's last PDF as a picture, to mark its columns on."""
    if current_user.role != "admin":
        abort(403)
    import io
    from flask import send_file
    from .. import matching, pricelists
    data = matching.pdf_file(wh) or abort(404)
    png = pricelists.page_png(data, request.args.get("p", 0, type=int))[0]
    return send_file(io.BytesIO(png), mimetype="image/png", max_age=300)


@bp.route("/match/import", methods=["POST"])
@login_required
def match_import():
    """رفع ملف المطابقة بعد المراجعة: كل القرارات بتنحفظ دفعة وحدة."""
    if current_user.role != "admin":
        abort(403)
    from .. import matching
    f = request.files.get("file")
    if not f or not f.filename:
        flash("ما اخترت ملف")
    else:
        try:
            n = matching.import_decisions(f.read(), current_user.name)
            flash("انربط %(linked)d · انرفض %(rejected)d · ما لقيت سطره %(skipped)d" % n)
        except Exception as e:     # not our review file: say so, change nothing
            db.session.rollback()
            flash("ما قدرت أقرأ الملف: %s" % e)
    warm_later(current_app._get_current_object(), wait=1)
    return redirect(url_for("main.screen", name="PCMatching"))


@bp.route("/match/decide", methods=["POST"])
@login_required
def match_decide():
    """صح = link the warehouse row to our item; غلط = never suggest that row again."""
    if current_user.role != "admin":
        abort(403)
    from ..models import PriceRow
    r = db.session.get(PriceRow, int(request.form["row"])) or abort(404)
    ok = request.form.get("ok") == "1"
    link = MatchLink.query.filter_by(supplier=r.wh, raw_name=r.name).first() or MatchLink(supplier=r.wh, raw_name=r.name)
    link.code, link.medicine_no = r.code, request.form.get("no")
    link.status, link.by = ("linked" if ok else "rejected"), current_user.name
    db.session.add(link)
    db.session.commit()
    db.session.refresh(r)
    db.session.expunge(r)          # kept in the matching cache after this request
    from .. import matching
    matching.decided(r, link.medicine_no, ok)
    if request.form.get("back") == "orders":
        flash("انربط ✓")
        return _orders_back("short")
    return redirect(url_for("main.screen", name="PCMatching"))


# helpers from other sections (imported last so sections can use each other)
from .orders import _orders_back  # noqa: E402
from .sync import warm_later  # noqa: E402
