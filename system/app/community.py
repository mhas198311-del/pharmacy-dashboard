"""H2O community, like WhatsApp groups (mohamad 15-12): each topic is a group,
inside it one running chat with voice notes, photos and files. Groups and
their members are set in PC settings (also per employee)."""
from datetime import datetime, timedelta
from flask import Blueprint, request, redirect, url_for, abort, flash, jsonify
from flask_login import login_required, current_user
from sqlalchemy import func
from . import db, attach
from .models import Topic, ChatSession, ChatMessage, ChatRead, User

cbp = Blueprint("community", __name__)
DEFAULT_TOPICS = ["طلبيات", "زبائن", "دوام", "إداري"]
TZ = timedelta(hours=3)                                     # Amman


def ensure_topics():
    if not Topic.query.first():
        for t in DEFAULT_TOPICS:
            db.session.add(Topic(name=t))
        db.session.commit()


def member_ids(t):
    return [int(m) for m in (t.members or "").split(",") if m.isdigit()]


def can_see(t, user=None):
    """Admins see every group; staff see groups they are in (a group with no members is for everyone)."""
    u = user or current_user
    mem = member_ids(t)
    return u.role == "admin" or not mem or u.id in mem


def main_session(t):
    """The group's running chat (older sessions stay as 📌 lines)."""
    s = ChatSession.query.filter_by(topic_id=t.id, status="main").first()
    if not s:
        s = ChatSession(topic_id=t.id, title=t.name, status="main", by_id=current_user.id)
        db.session.add(s)
        db.session.flush()
    return s


def _sessions():
    m = {}
    for s in ChatSession.query.all():
        m.setdefault(s.topic_id, []).append(s.id)
    return m


def _reads():
    return {r.topic_id: r.last_id or 0 for r in ChatRead.query.filter_by(user_id=current_user.id)}


def unread_total():
    """Badge on the nav button."""
    if not current_user.is_authenticated:
        return 0
    ss, rd, n = _sessions(), _reads(), 0
    for t in Topic.query.all():
        if ss.get(t.id) and can_see(t):
            n += ChatMessage.query.filter(ChatMessage.session_id.in_(ss[t.id]), ChatMessage.id > rd.get(t.id, 0),
                                          ChatMessage.user_id != current_user.id).count()
    return n


def _preview(m, names):
    if not m:
        return ""
    if m.deleted:
        return "🚫 انحذفت"
    a = attach.of("chat_msg", m.id)
    icon = ""
    if a:
        mt = a[0].mime or ""
        icon = "🎤 " if mt.startswith("audio") else "📷 " if mt.startswith("image") else "📎 "
    who = "أنت" if m.user_id == current_user.id else names.get(m.user_id, "")
    return "%s: %s%s" % (who, icon, (m.text or ("رسالة صوتية" if icon == "🎤 " else "صورة" if icon == "📷 " else "ملف" if icon else ""))[:60])


def _when(at):
    if not at:
        return ""
    loc, now = at + TZ, datetime.utcnow() + TZ
    if loc.date() == now.date():
        return loc.strftime("%H:%M")
    if loc.date() == (now - timedelta(days=1)).date():
        return "أمس"
    return loc.strftime("%d/%m/%Y")


def screen_ctx(name):
    ctx = {"is_admin": current_user.role == "admin"}
    users = {u.id: u for u in User.query.all()}
    names = {i: u.name for i, u in users.items()}
    ctx["names"] = names
    ensure_topics()
    ss, rd = _sessions(), _reads()
    if name == "Community":
        q = request.args.get("q", "").strip()
        groups = []
        for t in Topic.query.order_by(Topic.id).all():
            if not can_see(t):
                continue
            ids = ss.get(t.id, [])
            mq = ChatMessage.query.filter(ChatMessage.session_id.in_(ids or [-1]))
            if q:
                hit = mq.filter(ChatMessage.text.ilike("%" + q + "%"), ChatMessage.deleted.isnot(True)).order_by(ChatMessage.id.desc()).first()
                if not hit and q not in t.name:
                    continue
            last = mq.order_by(ChatMessage.id.desc()).first()
            unread = mq.filter(ChatMessage.id > rd.get(t.id, 0), ChatMessage.user_id != current_user.id).count()
            groups.append({"t": t, "last": last, "prev": _preview(hit if q and hit else last, names),
                           "when": _when(last.at if last else None), "unread": unread,
                           "sort": last.id if last else 0})
        groups.sort(key=lambda g: -g["sort"])
        ctx["groups"], ctx["q"] = groups, q
    elif name == "Chat":
        t = None
        if request.args.get("s"):                               # old links to a session
            s = db.session.get(ChatSession, int(request.args["s"]))
            t = db.session.get(Topic, s.topic_id) if s else None
        else:
            t = db.session.get(Topic, int(request.args.get("t") or 0))
        if not t:
            t = next((x for x in Topic.query.order_by(Topic.id) if can_see(x)), None) or abort(404)
        if not can_see(t):
            abort(403)
        ids = ss.get(t.id, [])
        msgs = ChatMessage.query.filter(ChatMessage.session_id.in_(ids or [-1])).order_by(ChatMessage.id.desc()).limit(400).all()[::-1]
        pins = {s.id: s.title for s in ChatSession.query.filter(ChatSession.topic_id == t.id, ChatSession.status != "main")}
        mem = member_ids(t)
        readers = [u for u in users.values() if u.active and (not mem or u.id in mem or u.role == "admin")]
        reads = {r.user_id: r.last_id or 0 for r in ChatRead.query.filter_by(topic_id=t.id)}
        by_id = {m.id: m for m in msgs}
        rows, day, seen_s = [], None, set()
        for m in msgs:
            loc = (m.at or datetime.utcnow()) + TZ
            if loc.date() != day:
                day = loc.date()
                now = (datetime.utcnow() + TZ).date()
                rows.append({"day": "اليوم" if day == now else "أمس" if day == now - timedelta(days=1) else loc.strftime("%d/%m/%Y")})
            if m.session_id in pins and m.session_id not in seen_s:
                seen_s.add(m.session_id)
                rows.append({"pin": pins[m.session_id], "sid": m.session_id})
            others = [u.id for u in readers if u.id != m.user_id]
            rows.append({"m": m, "time": loc.strftime("%H:%M"), "q": by_id.get(m.reply_to),
                         "seen": bool(others) and all(reads.get(i, 0) >= m.id for i in others)})
        ctx.update(topic=t, rows=rows, members=[names[i] for i in mem if i in names] if mem else None,
                   colors=["#1F7A8C", "#B5481F", "#6A4C93", "#2E7D32", "#C2185B", "#7A4F00", "#1565C0"])
        last = msgs[-1].id if msgs else 0
        ctx["last_id"] = last
        r = db.session.get(ChatRead, (current_user.id, t.id))
        if not r:
            db.session.add(ChatRead(user_id=current_user.id, topic_id=t.id, last_id=last))
        elif (r.last_id or 0) < last:
            r.last_id = last
        db.session.commit()
    return ctx


@cbp.route("/community/last/<int:tid>")
@login_required
def last(tid):
    """Newest message id of a group: the open chat reloads only when it changes."""
    ids = _sessions().get(tid, [-1])
    return jsonify(db.session.query(func.max(ChatMessage.id)).filter(ChatMessage.session_id.in_(ids)).scalar() or 0)


@cbp.route("/community/save", methods=["POST"])
@login_required
def save():
    f = request.form
    act = f.get("act")
    if act == "topic" and current_user.role == "admin" and f.get("name", "").strip():
        db.session.add(Topic(name=f["name"].strip()[:60]))
        db.session.commit()
        if f.get("back") == "settings":
            return redirect(url_for("main.screen", name="PCSettings", sec="chat"))
    elif act in ("members", "rename", "deltopic") and current_user.role == "admin":
        t = db.session.get(Topic, int(f["topic"])) or abort(404)
        if act == "members":
            t.members = ",".join(m for m in f.getlist("m") if m.isdigit())[:500] or None
        elif act == "rename" and f.get("name", "").strip():
            t.name = f["name"].strip()[:60]
        elif act == "deltopic" and not ChatSession.query.filter_by(topic_id=t.id).first():
            db.session.delete(t)
        db.session.commit()
        flash("انحفظ ✓")
        return redirect(url_for("main.screen", name="PCSettings", sec="chat"))
    elif act == "msg":
        t = db.session.get(Topic, int(f["t"])) or abort(404)
        if not can_see(t):
            abort(403)
        text = f.get("text", "").strip()[:1000]
        if text or request.files.getlist("att"):
            s = main_session(t)
            rt = f.get("reply_to")
            m = ChatMessage(session_id=s.id, user_id=current_user.id, text=text,
                            reply_to=int(rt) if rt and rt.isdigit() else None)
            db.session.add(m)
            db.session.flush()
            n = attach.save("chat_msg", m.id, current_user.id)
            if n < 0:
                flash("المرفقات لسا مش جاهزة (قرص التخزين)")
            if not text and n <= 0:
                db.session.rollback()
            else:
                db.session.commit()
        return redirect(url_for("main.screen", name="Chat", t=t.id))
    elif act == "del":
        m = db.session.get(ChatMessage, int(f["id"])) or abort(404)
        if m.user_id != current_user.id and current_user.role != "admin":
            abort(403)
        m.deleted = True
        db.session.commit()
        s = db.session.get(ChatSession, m.session_id)
        return redirect(url_for("main.screen", name="Chat", t=s.topic_id if s else 0))
    return redirect(url_for("main.screen", name="Community"))
