import json
import os
from flask import (Blueprint, render_template, request, redirect, url_for,
                   abort, flash)
from flask_login import login_user, logout_user, login_required, current_user
from . import db
from .models import User, GalaxyRow, SyncLog, MatchLink

bp = Blueprint("main", __name__)

INGEST_TOKEN = os.environ.get("INGEST_TOKEN", "")

_META = json.load(open(os.path.join(os.path.dirname(__file__), "screens_meta.json"),
                      encoding="utf-8"))

# Navigation groups shown on the launcher.
GROUPS = [
    ("شاشات الكمبيوتر", [
        ("Main", "الرئيسية"), ("PCOrders", "النواقص والطلبيات"),
        ("PCMatching", "المطابقة"), ("PCLists", "قوائم المستودعات"),
        ("PCSuppliers", "الموردين"), ("PCFiling", "الفهرسة"),
        ("PCCheques", "الشيكات"), ("PCReports", "التقارير"),
        ("PCInsurance", "التأمين"), ("PCStaff", "الموظفين"),
        ("PCMarketing", "الدعاية"), ("PCSettings", "الإعدادات"),
    ]),
    ("تطبيق الموظف (موبايل)", [
        ("Staff", "الرئيسية"), ("StaffShifts", "دوامي"),
        ("StaffRequest", "طلب صنف"), ("StaffSupply", "قائمة التزويد"),
        ("StaffPay", "راتبي"), ("StaffNotes", "الملاحظات"),
    ]),
    ("موبايل الإدارة", [
        ("Admin", "الموردين"), ("AdminOrders", "الطلبيات"),
        ("AdminCheques", "الشيكات"), ("AdminInsurance", "التأمين"),
        ("AdminStaff", "الموظفين"), ("AdminNotes", "ملاحظات المورد"),
        ("AdminDamaged", "توالف المورد"), ("AdminReturns", "المرتجع الأولي"),
        ("AdminStatement", "كشف الحساب"),
    ]),
    ("النقاش", [
        ("Community", "مجتمع H2O"), ("Chat", "داخل الجلسة"),
    ]),
    ("طباعة", [
        ("PrintNearExpiry", "ورقة قريب الانتهاء"),
    ]),
]

STAFF_ALLOWED = {"Community", "Chat"}
for _title, _items in GROUPS:
    if _title.startswith("تطبيق الموظف"):
        STAFF_ALLOWED |= {n for n, _lbl in _items}


@bp.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("main.launcher"))
    return redirect(url_for("main.login"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.launcher"))
    error = None
    if request.method == "POST":
        phone = (request.form.get("phone") or "").strip()
        pw = request.form.get("password") or ""
        user = User.query.filter_by(phone=phone).first()
        if user and user.check_password(pw):
            login_user(user)
            return redirect(url_for("main.launcher"))
        error = "رقم التلفون أو كلمة السر غير صحيحة"
    return render_template("login.html", error=error)


@bp.route("/logout")
def logout():
    logout_user()
    return redirect(url_for("main.login"))


@bp.route("/app")
@login_required
def launcher():
    if current_user.role == "admin":
        groups = GROUPS
    else:
        # staff sees only their app + discussion
        groups = [(t, [(n, lbl) for n, lbl in items if n in STAFF_ALLOWED])
                  for t, items in GROUPS]
        groups = [(t, items) for t, items in groups if items]
    return render_template("launcher.html", groups=groups, meta=_META)


@bp.route("/s/<name>")
@login_required
def screen(name):
    if name not in _META:
        abort(404)
    if current_user.role != "admin" and name not in STAFF_ALLOWED:
        abort(403)
    m = _META[name]
    return render_template("viewer.html", name=name, meta=m,
                           template="screens/%s.html" % name)


# ---- Galaxy read-only sync ingest -------------------------------------------
# The connector on mohamad's PC POSTs batches here. Read-only mirror: we only
# ever store what it sends; nothing is ever written back to Galaxy.
@bp.route("/ingest/<table>", methods=["POST"])
def ingest(table):
    if not INGEST_TOKEN or request.headers.get("X-Sync-Token") != INGEST_TOKEN:
        abort(401)
    if not table.replace("_", "").isalnum() or len(table) > 64:
        abort(400)
    payload = request.get_json(force=True, silent=True) or {}
    key_cols = payload.get("key") or []
    if isinstance(key_cols, str):
        key_cols = [key_cols]
    rows = payload.get("rows") or []
    if not key_cols:
        abort(400)
    n = 0
    for row in rows:
        try:
            rk = "|".join(str(row.get(k, "")) for k in key_cols)[:160]
        except Exception:
            continue
        db.session.merge(GalaxyRow(source_table=table, row_key=rk, data=row,
                                   synced_at=db.func.now()))
        n += 1
    db.session.add(SyncLog(source_table=table, rows=n, note=payload.get("note")))
    db.session.commit()
    return {"ok": True, "table": table, "rows": n}, 200


@bp.route("/api/items")
@login_required
def api_items():
    """Live search over our synced Galaxy items (MEDICINE_CARD), by name or barcode.
    The filter runs in the database (JSON text extract) and returns at most 30 rows,
    so we never load the whole mirror into Python per keystroke."""
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return {"items": []}
    # escape LIKE wildcards so a stray % or _ in the query can't match everything
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    name_col = GalaxyRow.data["TRADE_NAME"].as_string()
    bc_col = GalaxyRow.data["BAR_CODE"].as_string()
    rows = (db.session.query(GalaxyRow.data)
            .filter(GalaxyRow.source_table == "MEDICINE_CARD")
            .filter(db.or_(name_col.ilike(like, escape="\\"), bc_col == q))
            .limit(30).all())
    out = [{"no": d.get("MEDICINE_NO"), "name": str(d.get("TRADE_NAME") or ""),
            "barcode": str(d.get("BAR_CODE") or ""), "qty": d.get("QTY")}
           for (d,) in rows]
    return {"items": out}


@bp.route("/api/match", methods=["GET", "POST"])
@login_required
def api_match():
    """Save (POST) or look up (GET) the link from a supplier's raw item name to
    one of our items. Saving is what makes the system recognise the name next time."""
    if request.method == "GET":
        raw = (request.args.get("raw_name") or "").strip()
        supplier = (request.args.get("supplier") or "").strip()
        if not raw:
            return {"link": None}
        link = MatchLink.query.filter_by(supplier=supplier, raw_name=raw).first()
        if not link:
            return {"link": None}
        return {"link": {"status": link.status, "medicine_no": link.medicine_no}}

    data = request.get_json(force=True, silent=True) or {}
    raw = (data.get("raw_name") or "").strip()
    if not raw:
        return {"ok": False, "error": "raw_name required"}, 400
    supplier = (data.get("supplier") or "").strip()
    action = data.get("action") or "link"
    link = MatchLink.query.filter_by(supplier=supplier, raw_name=raw).first()
    if not link:
        link = MatchLink(supplier=supplier, raw_name=raw)
        db.session.add(link)
    if action == "ignore":
        link.status, link.medicine_no = "ignored", None
    else:
        mno = data.get("medicine_no")
        if mno in (None, ""):
            return {"ok": False, "error": "medicine_no required"}, 400
        link.status, link.medicine_no = "linked", str(mno)
    link.by = getattr(current_user, "name", None)
    db.session.commit()
    return {"ok": True, "status": link.status, "medicine_no": link.medicine_no}


@bp.route("/api/suppliers")
@login_required
def api_suppliers():
    """Supplier list (name, balance, item count) for the suppliers screen."""
    if current_user.role != "admin":
        abort(403)
    from . import galaxy
    cc = request.args.get("cost_center", "0") or None
    return {"suppliers": galaxy.suppliers(cost_center=cc)}


@bp.route("/api/supplier/<agent_no>")
@login_required
def api_supplier(agent_no):
    """One supplier: header + account statement."""
    if current_user.role != "admin":
        abort(403)
    from . import galaxy
    cc = request.args.get("cost_center", "0") or None
    d = galaxy.supplier_detail(agent_no, cost_center=cc)
    if d is None:
        abort(404)
    return d


@bp.route("/sync-status")
@login_required
def sync_status():
    if current_user.role != "admin":
        abort(403)
    logs = (SyncLog.query.order_by(SyncLog.at.desc()).limit(50).all())
    return render_template("sync_status.html", logs=logs)
