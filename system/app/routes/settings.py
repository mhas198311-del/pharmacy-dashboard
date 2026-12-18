"""PC settings that are not part of one section (WhatsApp texts)."""
from .base import *  # noqa: F401,F403  (bp, db, flask helpers, models used everywhere)


@bp.route("/settings/msgs", methods=["POST"])
@login_required
def settings_msgs():
    if current_user.role != "admin":
        abort(403)
    from .. import msgs
    from ..models import Setting
    f = request.form
    k = f.get("key")
    if k in msgs.TEXTS:
        st = db.session.get(Setting, "msg:" + k)
        if f.get("reset") or not (f.get("text") or "").strip():
            if st:
                db.session.delete(st)
        else:
            db.session.merge(Setting(key="msg:" + k, value=f["text"].replace("\r\n", "\n")[:2000]))
        db.session.commit()
        flash("انحفظ ✓")
    return redirect(url_for("main.screen", name="PCSettings", sec="msgs"))
