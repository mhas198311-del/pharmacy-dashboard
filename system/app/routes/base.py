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

# PC top menus (mohamad 18-12): every PC screen and every settings section has a place,
# each choice opens as a tab. (label, [(item, url, new_window)]); one item = a plain link.
_SET = [("emp", "الموظفين"), ("hol", "الشفتات والعطل"), ("tasks", "مهام الشفت"), ("ins", "التأمين"),
        ("wh", "الموردين"), ("notes", "ملاحظات الموردين"), ("fil", "الفهرسة"), ("chq", "الشيكات"),
        ("chat", "النقاش"), ("msgs", "رسائل الواتس اب")]
PC_MENUS = [
    ("الرئيسية", [("الرئيسية", "/s/Main", 0)]),
    ("المشتريات", [("النواقص", "/s/PCOrders?tab=short", 0), ("الطلبيات", "/s/PCOrders?tab=orders", 0),
                   ("التبادل بين الفرعين", "/s/PCOrders?tab=transfer", 0), ("أصناف جديدة", "/s/PCOrders?tab=new", 0),
                   ("قوائم المستودعات", "/s/PCLists", 0), ("المطابقة", "/s/PCMatching", 0)]),
    ("الموردين", [("قائمة الموردين", "/s/PCSuppliers", 0), ("كشف حساب مورد", "/s/PCReports?r=stmt", 0),
                  ("المرتجعات الأولية المغلقة", "/s/PCReports?r=ret", 0),
                  ("الأدوية المنتهية (المستودع)", "/s/PCReports?r=exp", 0)]),
    ("المالية", [("الشيكات", "/s/PCCheques", 0), ("التزامات شهرية", "/s/PCCheques?v=ob", 0),
                 ("الفهرسة", "/s/PCFiling", 0), ("تقارير الشيكات", "/s/PCReports?r=chq", 0)]),
    ("التأمين", [("الشركات والمطالبات", "/s/PCInsurance?tab=comp", 0), ("الدفعات", "/s/PCInsurance?tab=pay", 0),
                 ("الاعتراضات", "/s/PCInsurance?tab=obj", 0)]),
    ("الموظفين", [("الشفتات والدوام", "/s/PCStaff?tab=shifts", 0), ("الرواتب", "/s/PCStaff?tab=pay", 0),
                  ("طلبات الأصناف", "/s/PCStaff?tab=items", 0), ("الملاحظات", "/s/PCStaff?tab=notes", 0),
                  ("مناوبات الجمعة", "/s/PCSettings?sec=hol", 0), ("مجتمع H2O", "/s/Community", 1)]),
    ("الدعاية", [("مرشحين للعرض", "/s/PCMarketing?tab=cand", 0), ("على العرض", "/s/PCMarketing?tab=on", 0),
                 ("ورقة قرب الانتهاء", "/print/near-expiry", 1)]),
    ("الإعدادات", [(t, "/s/PCSettings?sec=" + k, 0) for k, t in _SET] + [("حالة المزامنة", "/sync-status", 1)]),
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
