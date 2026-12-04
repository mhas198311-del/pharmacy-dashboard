import json
import os
from flask import (Blueprint, render_template, request, redirect, url_for,
                   abort, flash)
from flask_login import login_user, logout_user, login_required, current_user
from . import db
from .models import User

bp = Blueprint("main", __name__)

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
