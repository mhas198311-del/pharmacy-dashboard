"""Supplier notes, opening balance, terms, deals popup, returns message to the rep."""
from .base import *  # noqa: F401,F403  (bp, db, flask helpers, models used everywhere)


NOTE_KINDS = ["فرق سعر", "بونص", "انتهاء", "كمية", "تأخير", "المندوب", "غير"]


def note_kinds():
    """Supplier note titles, edited by the admin in PC settings (mohamad 13-12)."""
    from ..models import Setting
    s = db.session.get(Setting, "note_kinds")
    return [k for k in s.value.split("|") if k] if s and s.value else list(NOTE_KINDS)


@bp.route("/settings/note-kinds", methods=["POST"])
@login_required
def settings_note_kinds():
    if current_user.role != "admin":
        abort(403)
    from ..models import Setting, SupplierNote
    f = request.form
    kinds = note_kinds()
    new = (f.get("new") or "").replace("|", " ").strip()[:40]
    old = f.get("old", "")
    if f.get("add") and new and new not in kinds:
        kinds.append(new)
    elif f.get("del") and old in kinds and len(kinds) > 1:
        kinds.remove(old)
    elif f.get("ren") and old in kinds and new and new not in kinds:
        kinds[kinds.index(old)] = new
        SupplierNote.query.filter_by(kind=old).update({"kind": new})   # old notes follow the new title
    if len("|".join(kinds)) > 255:
        flash("العناوين كثير، احذف وحدة أول")
    else:
        st = db.session.get(Setting, "note_kinds") or Setting(key="note_kinds")
        st.value = "|".join(kinds)
        db.session.add(st)
        db.session.commit()
    return redirect(url_for("main.screen", name="PCSettings", sec="notes"))


@bp.route("/deals/<item>")
@login_required
def deals(item):
    """ℹ️ on an item: its bonuses and discounts of the last 12 months, with date and supplier."""
    if current_user.role != "admin":
        abort(403)
    from .. import orders
    return render_template("deals.html", rows=orders.deals(item)[:60])


@bp.route("/returns/send", methods=["POST"])
@login_required
def returns_send():
    """Send a preliminary return's details to the supplier's rep (number asked once, then kept)."""
    if current_user.role != "admin":
        abort(403)
    from .. import msgs
    from ..models import Setting
    f = request.form
    key = "rep:" + f["agent"]
    ph = re.sub(r"[^\d]", "", f.get("phone", ""))
    if ph:
        db.session.merge(Setting(key=key, value=ph))
        db.session.commit()
    rep = db.session.get(Setting, key)
    return redirect(msgs.link(rep.value if rep else "", msgs.text("returns", **{
        "المورد": f["agent"], "الرقم": f.get("number", ""), "التاريخ": f.get("date", ""),
        "الفرع": f.get("branch", ""), "المبلغ": f.get("total", "")})))


@bp.route("/api/suppliers")
@login_required
def api_suppliers():
    if current_user.role != "admin":
        abort(403)
    from .. import galaxy
    return {"suppliers": galaxy.suppliers()}


@bp.route("/supplier/note", methods=["POST"])
@login_required
def supplier_note():
    """Staff or admin note about a supplier / its rep."""
    from ..models import SupplierNote
    f = request.form
    from .. import attach
    a = re.search(r"(\d+)\s*$", f.get("a", "").strip())
    has = any(x.filename for x in request.files.getlist("att"))
    if a and (f.get("text", "").strip() or has):
        n = SupplierNote(agent_no=a.group(1), kind=f.get("kind", ""), text=f.get("text", "").strip()[:500] or "📎",
                         by=current_user.name, by_id=current_user.id,
                         # an admin's note waits for the other admin (mohamad 16-12); with one admin it needs no answer
                         done=current_user.role == "admin" and not User.query.filter(
                             User.role == "admin", User.active.is_(True), User.id != current_user.id).first())
        db.session.add(n)
        db.session.flush()
        if attach.save("sup_note", n.id, current_user.id) < 0:
            flash("المرفقات لسا مش جاهزة (قرص التخزين)")
        db.session.commit()
        flash("انحفظت ✓")
    back = f.get("back", "AdminNotes")
    if back == "PCSuppliers":
        return redirect(url_for("main.screen", name=back, agent=f.get("a"), tab="notes"))
    if back == "AdminSupplier":
        return redirect(url_for("main.screen", name=back, a=f.get("a"), tab="notes"))
    return redirect(url_for("main.screen", name=back, a=f.get("a")) if back == "AdminNotes"
                    else url_for("main.screen", name=back))


@bp.route("/supplier/note/done", methods=["POST"])
@login_required
def supplier_note_done():
    """Admin on a rep note: تمت (it leaves the count), or open a discussion
    session "<supplier>: <short title>" with the note as its first message,
    to tell the staff what to do (mohamad 10-12)."""
    if current_user.role != "admin":
        abort(403)
    from .. import galaxy
    from ..models import SupplierNote, Topic, ChatSession, ChatMessage
    f = request.form
    n = db.session.get(SupplierNote, int(f["id"])) or abort(404)
    n.done = True
    title = (f.get("title") or "").strip()
    if title:
        t = Topic.query.filter_by(name="طلبيات").first() or Topic.query.order_by(Topic.id).first()
        s = ChatSession(topic_id=t.id if t else None, by_id=current_user.id,
                        title=("%s: %s" % (dict(galaxy.agents_list()).get(n.agent_no, n.agent_no), title))[:120])
        db.session.add(s)
        db.session.flush()
        db.session.add(ChatMessage(session_id=s.id, user_id=current_user.id,
                                   text=("ملاحظة %s (%s): %s" % (n.by or "", n.kind or "", n.text))[:1000]))
        n.session_id = s.id
        db.session.commit()
        return redirect(url_for("main.screen", name="Chat", s=s.id))
    db.session.commit()
    return redirect(url_for("main.screen", name="AdminSupplier", a=n.agent_no, tab="notes"))


@bp.route("/supplier/<agent_no>/opening", methods=["POST"])
@login_required
def supplier_opening(agent_no):
    """Save the opening balance + its date that mohamad enters for a supplier."""
    if current_user.role != "admin":
        abort(403)
    from datetime import date
    from ..models import SupplierOpening
    try:
        amount = float(request.form.get("amount", "").replace(",", ""))
        day = date.fromisoformat(request.form.get("date", ""))
    except ValueError:
        flash("اكتب الرصيد والتاريخ صح")
        return redirect(url_for("main.screen", name="PCSuppliers", agent=agent_no))
    op = db.session.get(SupplierOpening, agent_no) or SupplierOpening(agent_no=agent_no)
    op.amount, op.date, op.by = amount, day, current_user.name
    db.session.add(op)
    db.session.commit()
    return redirect(url_for("main.screen", name="PCSuppliers", agent=agent_no))


@bp.route("/supplier/terms", methods=["POST"])
@login_required
def supplier_terms():
    """Save one supplier's (or the default "*") credit / statement / order-month settings."""
    if current_user.role != "admin":
        abort(403)
    from ..models import SupplierTerm, Setting
    f = request.form
    no = f.get("agent_no", "").strip()
    t = db.session.get(SupplierTerm, no) or SupplierTerm(agent_no=no)

    def num(k, lo, hi):
        v = f.get(k, "").strip()
        return min(max(int(v), lo), hi) if v.isdigit() else None
    t.days, t.basis = num("days", 0, 365), (f.get("basis") or None)
    t.stmt_day, t.order_day = num("stmt_day", 1, 28), num("order_day", 1, 28)
    db.session.add(t)
    ver = db.session.get(Setting, "terms_ver") or Setting(key="terms_ver", value="0")
    ver.value = str(int(ver.value or 0) + 1)
    db.session.add(ver)
    db.session.commit()
    return redirect(url_for("main.screen", name="PCSettings", sec="wh"))
