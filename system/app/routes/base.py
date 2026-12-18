"""Shared by every route section: the blueprint, screen list, launcher groups."""
import re
import json
import os
from flask import (current_app, Blueprint, render_template, request, redirect, url_for,
                   abort, flash, jsonify)
from flask_login import login_user, logout_user, login_required, current_user
from sqlalchemy.exc import DataError as DBError
from .. import db
from ..models import User, GalaxyRow, SyncLog, MatchLink

bp = Blueprint("main", __name__)

INGEST_TOKEN = os.environ.get("INGEST_TOKEN", "")

_META = json.load(open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "screens_meta.json"),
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
        ("StaffAccount", "حسابي"), ("StaffPay", "تفاصيل الراتب"), ("StaffNotes", "الملاحظات"),
    ]),
    ("موبايل الإدارة", [
        ("AdminHome", "الرئيسية"), ("Admin", "الموردين"), ("AdminSupplier", "صفحة المورد"), ("AdminOrders", "الطلبيات"),
        ("AdminCheques", "الشيكات"), ("AdminInsurance", "التأمين"),
        ("AdminStaff", "الموظفين"), ("AdminNotes", "ملاحظات المورد"),
        ("AdminDamaged", "توالف المورد"), ("AdminReturns", "المرتجع الأولي"),
        ("AdminStatement", "كشف الحساب"),
    ]),
    ("النقاش", [
        ("Community", "مجتمع H2O"), ("Chat", "داخل المجموعة"),
    ]),
    ("طباعة", [
        ("PrintNearExpiry", "ورقة قريب الانتهاء"),
    ]),
]

LIVE_SCREENS = {"PCSuppliers", "PCOrders", "PCCheques", "PCMatching", "PrintNearExpiry", "PCFiling",
                "PCStaff", "PCSettings", "Staff", "StaffShifts", "StaffPay", "StaffNotes", "StaffAccount",
                "StaffRequest", "StaffSupply", "Main", "PCMarketing", "PCReports", "PCLists", "Admin", "AdminStatement", "AdminReturns",
                "AdminOrders", "AdminSupplier", "AdminCheques", "AdminStaff", "Community", "Chat", "AdminNotes", "AdminDamaged", "PCInsurance", "AdminInsurance", "AdminHome"}
STAFF_ALLOWED = {"Community", "Chat"}
for _title, _items in GROUPS:
    if _title.startswith("تطبيق الموظف"):
        STAFF_ALLOWED |= {n for n, _lbl in _items}



__all__ = [k for k in dir() if not k.startswith("__")]  # every name above goes to the sections
