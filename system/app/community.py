"""H2O community: topics -> sessions -> messages (agreement: النقاش الداخلي)."""
from datetime import datetime, timedelta
from flask import Blueprint, request, redirect, url_for, abort, flash
from flask_login import login_required, current_user
from . import db
from .models import Topic, ChatSession, ChatMessage, User

cbp = Blueprint("community", __name__)
DEFAULT_TOPICS = ["طلبيات", "زبائن", "دوام", "إداري"]


def screen_ctx(name):
    ctx = {"is_admin": current_user.role == "admin"}
    names = {u.id: u.name for u in User.query.all()}
    ctx["names"] = names
    if name == "Community":
        if not Topic.query.first():
            for t in DEFAULT_TOPICS:
                db.session.add(Topic(name=t))
            db.session.commit()
        q = request.args.get("q", "").strip()
        hits = None
        if q:
            ids = {m.session_id for m in ChatMessage.query.filter(ChatMessage.text.ilike("%" + q + "%"))}
            ids |= {s.id for s in ChatSession.query.filter(ChatSession.title.ilike("%" + q + "%"))}
            hits = ids
        topics = []
        for t in Topic.query.order_by(Topic.id).all():
            rows = []
            for s in ChatSession.query.filter_by(topic_id=t.id).order_by(ChatSession.status.desc(), ChatSession.at.desc()).limit(30):
                if hits is not None and s.id not in hits:
                    continue
                last = ChatMessage.query.filter_by(session_id=s.id).order_by(ChatMessage.id.desc()).first()
                n = ChatMessage.query.filter_by(session_id=s.id).count()
                rows.append({"s": s, "last": last, "n": n})
            topics.append({"t": t, "rows": rows})
        ctx["topics"], ctx["q"] = topics, q
    elif name == "Chat":
        s = db.session.get(ChatSession, int(request.args.get("s") or 0))
        ctx["sess"] = s
        ctx["topic"] = db.session.get(Topic, s.topic_id) if s else None
        ctx["timedelta_3"] = timedelta(hours=3)
        ctx["msgs"] = ChatMessage.query.filter_by(session_id=s.id).order_by(ChatMessage.id).all() if s else []
    return ctx


@cbp.route("/community/save", methods=["POST"])
@login_required
def save():
    f = request.form
    act = f.get("act")
    if act == "topic" and current_user.role == "admin" and f.get("name", "").strip():
        db.session.add(Topic(name=f["name"].strip()[:60]))
        db.session.commit()
    elif act == "session" and f.get("title", "").strip():
        s = ChatSession(topic_id=int(f["topic"]), title=f["title"].strip()[:120], by_id=current_user.id)
        db.session.add(s)
        db.session.commit()
        return redirect(url_for("main.screen", name="Chat", s=s.id))
    elif act == "msg":
        s = db.session.get(ChatSession, int(f["s"])) or abort(404)
        if f.get("text", "").strip() and s.status == "open":
            db.session.add(ChatMessage(session_id=s.id, user_id=current_user.id, text=f["text"].strip()[:1000]))
            db.session.commit()
        return redirect(url_for("main.screen", name="Chat", s=s.id))
    elif act in ("close", "reopen") and current_user.role == "admin":
        s = db.session.get(ChatSession, int(f["s"])) or abort(404)
        s.status = "closed" if act == "close" else "open"
        if act == "close":
            s.decision = f.get("decision", "").strip()[:300]
        db.session.commit()
        return redirect(url_for("main.screen", name="Chat", s=s.id))
    return redirect(url_for("main.screen", name="Community"))
