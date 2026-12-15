"""Voice notes, photos and files on notes and item requests (mohamad 15-12).

Files live on the server's disk (Render disk mounted at /var/data), never in
the database. Each one is kept 90 days, then deleted; the note itself stays.
kind: "staff_note" | "sup_note" | "item_req", ref = that row's id.
"""
import os
import uuid
from datetime import datetime, timedelta

from flask import Blueprint, abort, current_app, g, request, send_from_directory
from flask_login import login_required
from werkzeug.utils import secure_filename

from . import db

KEEP_DAYS = 90
MAX_BYTES = 15 * 1024 * 1024
abp = Blueprint("att", __name__)


class Attachment(db.Model):
    __tablename__ = "attachments"
    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(12), index=True)
    ref = db.Column(db.Integer, index=True)
    fname = db.Column(db.String(80))                 # stored name
    orig = db.Column(db.String(160))                 # the name it came with
    mime = db.Column(db.String(80))
    size = db.Column(db.Integer)
    by_id = db.Column(db.Integer)
    at = db.Column(db.DateTime, server_default=db.func.now())


def folder():
    """The disk folder, or None on the live server while no disk is mounted
    (its own disk is wiped on every deploy)."""
    d = os.environ.get("UPLOAD_DIR")
    if not d:
        if os.path.isdir("/var/data"):
            d = "/var/data/uploads"
        elif os.environ.get("RENDER"):
            return None
        else:
            d = os.path.join(current_app.instance_path, "uploads")
    os.makedirs(d, exist_ok=True)
    return d


def save(kind, ref, user_id):
    """Store the files sent in the form field "att". Returns how many were
    saved, or -1 when files came but there is no disk yet."""
    files = [f for f in request.files.getlist("att") if f and f.filename]
    if not files:
        return 0
    d = folder()
    if d is None:
        return -1
    n = 0
    for f in files:
        data = f.read(MAX_BYTES + 1)
        if not data or len(data) > MAX_BYTES:
            continue
        ext = os.path.splitext(secure_filename(f.filename) or "")[1][:10].lower()
        name = uuid.uuid4().hex + ext
        with open(os.path.join(d, name), "wb") as out:
            out.write(data)
        db.session.add(Attachment(kind=kind, ref=ref, fname=name, orig=(f.filename or "")[:160],
                                  mime=(f.mimetype or "")[:80], size=len(data), by_id=user_id))
        n += 1
    cleanup()
    return n


def cleanup():
    """Delete files older than KEEP_DAYS (the note or request stays)."""
    d = folder()
    old = Attachment.query.filter(Attachment.at < datetime.utcnow() - timedelta(days=KEEP_DAYS)).all()
    for a in old:
        if d:
            try:
                os.remove(os.path.join(d, a.fname))
            except OSError:
                pass
        db.session.delete(a)


def of(kind, ref):
    """Attachments of one row (loaded once per page and kind)."""
    cache = g.setdefault("_atts", {})
    if kind not in cache:
        m = {}
        for a in Attachment.query.filter_by(kind=kind).order_by(Attachment.id):
            m.setdefault(a.ref, []).append(a)
        cache[kind] = m
    return cache[kind].get(ref, [])


@abp.route("/att/<int:aid>")
@login_required
def get(aid):
    a = db.session.get(Attachment, aid) or abort(404)
    d = folder() or abort(404)
    return send_from_directory(d, a.fname, mimetype=a.mime or None, download_name=a.orig or a.fname,
                               as_attachment=not (a.mime or "").startswith(("image/", "audio/", "video/", "application/pdf")),
                               max_age=86400)
