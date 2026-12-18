"""Staff module: employees (settings), shifts, worked time, pay, requests,
notes and item requests. Rules are in the agreements file (قسم الموظفين)."""
import secrets
from datetime import date, timedelta, datetime
from flask import Blueprint, request, redirect, url_for, abort, flash
from flask_login import login_required, current_user
from . import db
from .models import (User, Holiday, Shift, TimeEntry, StaffRequest, PayAdjust,
                     StaffNote, ItemRequest, ShiftTask, TaskDone, OnCall)

sbp = Blueprint("staff", __name__)
SLOTS = ["H2O A", "H2O B", "Pharmacity A", "Pharmacity B"]
DAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
KINDS = {"leave": "إجازة", "withdraw": "سحب من الراتب", "punch": "تصحيح وقت", "swap": "تبديل شفت"}
BASE_PER_DAY = 6          # base hours per official day (Sat-Thu, not a holiday)
LEAVE_HOURS = 6           # monthly leave allowance at normal rate


def _admin():
    if current_user.role != "admin":
        abort(403)


def week_start(d):
    """Saturday on or before d."""
    return d - timedelta(days=(d.weekday() - 5) % 7)


def amman_now():
    return datetime.utcnow() + timedelta(hours=3)


def _free_subs(day, skip=()):
    """Substitutes free on `day`, in the admin's order: no shift that day, the
    weekday not marked unavailable, not already asked for that day."""
    busy = {s.user_id for s in Shift.query.filter_by(day=day)}
    busy |= {r.other_user for r in StaffRequest.query.filter_by(day=day, kind="leave", status="offer")}
    out = []
    for u in users():
        if u.kind != "بديل" or u.id in busy or str(u.id) in skip:
            continue
        if str(day.weekday()) in (u.off_days or "").split(","):
            continue
        out.append(u)
    return sorted(out, key=lambda u: (u.sub_order is None, u.sub_order or 0, u.name))


def route_leave(r):
    """Ask the next free substitute (answer by 3 PM the next day), else nosub."""
    skip = set(filter(None, (r.tried or "").split(",")))
    subs = _free_subs(r.day, skip)
    if subs:
        n = amman_now()
        r.other_user, r.status = subs[0].id, "offer"
        r.deadline = datetime(n.year, n.month, n.day, 15) + timedelta(days=1)
    else:
        r.other_user, r.status, r.deadline = None, "nosub", None


def advance_offers():
    """Substitutes who did not answer in time: pass the request to the next one."""
    late = StaffRequest.query.filter(StaffRequest.status == "offer", StaffRequest.kind == "leave",
                                     StaffRequest.deadline < amman_now()).all()
    for r in late:
        r.tried = ",".join(filter(None, [r.tried, str(r.other_user)]))
        route_leave(r)
    if late:
        db.session.commit()


def alt_days(user_id, start, n=14):
    """Days I work in the next n days where a substitute is free."""
    out = []
    for s in Shift.query.filter(Shift.user_id == user_id, Shift.day >= start,
                                Shift.day < start + timedelta(days=n)).order_by(Shift.day):
        if s.day not in out and _free_subs(s.day):
            out.append(s.day)
    return out[:6]


def _note(target_kind, target, text):
    db.session.add(StaffNote(target_kind=target_kind, target=str(target) if target else None,
                             text=text[:500], by_id=current_user.id))


def slot_times():
    """Default start/end per shift slot (settings), e.g. {"H2O A": ("08:00", "14:00")}."""
    from .models import Setting
    out = {}
    for st in Setting.query.filter(Setting.key.like("slot_time:%")):
        a, _, b = (st.value or "").partition("-")
        out[st.key[10:]] = (a.strip(), b.strip())
    return out


@sbp.route("/staff/slot-times", methods=["POST"])
@login_required
def slot_times_save():
    _admin()
    import re
    from .models import Setting
    for i, slot in enumerate(SLOTS):
        a, b = request.form.get("s%d" % i, ""), request.form.get("e%d" % i, "")
        if re.fullmatch(r"\d{2}:\d{2}", a) and re.fullmatch(r"\d{2}:\d{2}", b):
            db.session.merge(Setting(key="slot_time:" + slot, value=a + "-" + b))
    db.session.commit()
    flash("انحفظت أوقات الشفتات ✓")
    return _back("PCSettings", sec="hol")


def holidays():
    return {h.day for h in Holiday.query.all()}


def users(active_only=True):
    q = User.query.filter(User.role.in_(("staff", "admin")))
    if active_only:
        q = q.filter(User.active.is_(True))
    return q.order_by(User.kind, User.sub_order, User.name).all()


# ---- pay ---------------------------------------------------------------------
def pay(user, year, month, upto=None):
    """Month pay for one employee. Each week (Sat-Fri) is cut at the month's
    edges; its base = 6 h x official days in that part. Hours above base, and
    all Friday/holiday hours, are overtime (x1.5). +6 h leave allowance at the
    normal rate; bonuses/deductions; minus approved withdrawals."""
    first = date(year, month, 1)
    last = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1))
    if upto:
        last = min(last, upto)
    hol = holidays()
    entries = {}
    for e in TimeEntry.query.filter(TimeEntry.user_id == user.id, TimeEntry.status == "approved",
                                    TimeEntry.day >= first, TimeEntry.day <= last).all():
        entries[e.day] = entries.get(e.day, 0) + e.hours
    normal = overtime = 0.0
    days = []
    d = first
    while d <= last:
        ws = max(week_start(d), first)
        we = min(ws + timedelta(days=6 - (ws - week_start(ws)).days), last)
        base = sum(BASE_PER_DAY for i in range((we - ws).days + 1)
                   if (ws + timedelta(i)).weekday() != 4 and (ws + timedelta(i)) not in hol)
        used = 0.0
        for i in range((we - ws).days + 1):
            day = ws + timedelta(i)
            h = entries.get(day, 0.0)
            if day.weekday() == 4 or day in hol:
                n, o = 0.0, h
            else:
                n = min(h, max(0.0, base - used))
                o = h - n
                used += n
            normal += n
            overtime += o
            if h:
                days.append({"day": day, "hours": h, "normal": n, "over": o})
        d = we + timedelta(days=1)
    rate = user.rate or 0.0
    adj = PayAdjust.query.filter(PayAdjust.user_id == user.id, PayAdjust.day >= first,
                                 PayAdjust.day <= last).all()
    wd = StaffRequest.query.filter(StaffRequest.user_id == user.id, StaffRequest.kind == "withdraw",
                                   StaffRequest.status != "rejected", StaffRequest.day >= first,
                                   StaffRequest.day <= last).all()
    leave = LEAVE_HOURS if user.kind != "بديل" else 0      # allowance is for regular staff
    gross = normal * rate + overtime * rate * 1.5 + leave * rate
    adj_total = sum(a.amount for a in adj)
    wd_total = sum(w.amount or 0 for w in wd)
    return {"user": user, "normal": round(normal, 2), "over": round(overtime, 2),
            "leave": leave, "gross": round(gross, 3), "adjust": round(adj_total, 3),
            "withdraw": round(wd_total, 3), "net": round(gross + adj_total - wd_total, 3),
            "days": days, "adjusts": adj, "withdraws": wd}


# ---- screen data ---------------------------------------------------------------
def week_grid(ws):
    names = {u.id: u.name for u in User.query.all()}
    shifts = {(s.day, s.slot): s for s in Shift.query.filter(
        Shift.day >= ws, Shift.day <= ws + timedelta(days=6)).all()}
    hol = holidays()
    rows = []
    for i in range(7):
        d = ws + timedelta(days=i)
        cells = []
        for slot in SLOTS:
            s = shifts.get((d, slot))
            cells.append({"slot": slot, "shift": s, "name": names.get(s.user_id) if s else None,
                          "replaces": names.get(s.replaces) if s and s.replaces else None})
        rows.append({"day": d, "dname": DAYS[d.weekday()], "cells": cells,
                     "friday": d.weekday() == 4, "holiday": d in hol, "today": d == date.today()})
    return rows


def screen_ctx(name):
    """Extra template data for the staff-related screens."""
    ctx = {}
    me = current_user
    today = date.today()
    if name == "PCSettings":
        ctx["emps"] = users(active_only=False)
        ctx["hols"] = Holiday.query.order_by(Holiday.day).all()
        ctx["tasks"] = ShiftTask.query.order_by(ShiftTask.slot, ShiftTask.id).all()
        ctx["slots"] = SLOTS
        ctx["slot_times"] = slot_times()
        ctx["oncall"], ctx["oncall_n"], ctx["DAYS"] = oncall_upcoming(fridays=4), OnCall.query.count(), DAYS
        from .models import GalaxyRow   # people saved on the fingerprint device (sync table FP_USER)
        fpu = sorted(((d.get("BRANCH") or "H2O", d.get("USER_ID"), d.get("NAME") or "") for (d,) in db.session.query(GalaxyRow.data)
                      .filter(GalaxyRow.source_table == "FP_USER")), key=lambda x: str(x[1]).zfill(9))
        ctx["fp_users"] = {b: [(i, n) for bb, i, n in fpu if bb == b] for b in ("H2O", "Pharmacity")}
        if request.args.get("sec", "emp") in ("chat", "emp"):
            from .models import Topic, ChatSession
            from . import community
            community.ensure_topics()
            ctx["topics_all"] = Topic.query.order_by(Topic.id).all()
            ctx["topics_used"] = {s.topic_id for s in ChatSession.query.all()}
        if request.args.get("sec") == "msgs":
            from . import msgs
            ctx["msg_texts"] = [(k, t, msgs.raw(k), f, d) for k, (t, d, f) in msgs.TEXTS.items()]
        ctx["base_url"] = request.host_url.rstrip("/").replace("http://h2o", "https://h2o")
        if request.args.get("sec") == "wh":
            from . import filing, galaxy
            from .models import SupplierTerm
            tm = galaxy.terms()
            rows = {t.agent_no: t for t in SupplierTerm.query.all()}
            names, act = filing._active_suppliers()
            act = sorted(set(act) | (set(rows) - {"*"}), key=lambda n: (names.get(n) or n).strip())
            out = []
            for no in ["*"] + act:
                tg = galaxy.order_target(no, tm)
                out.append((no, "الافتراضي (كل الموردين)" if no == "*" else (names.get(no) or no),
                            rows.get(no), galaxy._term(tm, no), "%d/%d" % (tg.day, tg.month)))
            ctx["sup_terms"] = out
        if request.args.get("sec") == "ins":
            from . import insurance
            ctx["ins_fee"] = round(insurance.service() * 100, 2)
            ctx["ins_comps"] = [(c, n, insurance.match_method(c)) for c, n in
                                sorted(insurance.companies().items(), key=lambda x: x[1])]
        if request.args.get("sec") == "fil":
            from . import filing
            from .models import SupplierPage
            from .galaxy import _rows, _no, _name, agents_list
            names = dict(agents_list())
            ctx["fl_files"], ctx["fl_per"] = filing.layout()
            byf = {}
            for p in SupplierPage.query.all():
                k = filing._page_key(p.page)
                byf.setdefault(k[1] if k[0] == 0 else 0, []).append((k, names.get(p.agent_no, p.agent_no)))
            ctx["fl_list"] = [(f, [n for _k, n in sorted(v)]) for f, v in sorted(byf.items())]
    elif name == "PCStaff":
        advance_offers()
        ctx["today"] = today
        ctx["tab"] = request.args.get("tab", "shifts")
        try:
            ws = week_start(date.fromisoformat(request.args.get("w", "")))
        except ValueError:
            ws = week_start(today)
        ctx["ws"], ctx["grid"], ctx["slots"] = ws, week_grid(ws), SLOTS
        ctx["timedelta"] = timedelta
        ctx["emps"] = users()
        names = {u.id: u.name for u in User.query.all()}
        ctx["names"] = names
        ctx["pending"] = StaffRequest.query.filter_by(status="pending").order_by(StaffRequest.at).all()
        ctx["pending_times"] = TimeEntry.query.filter_by(status="pending").order_by(TimeEntry.day).all()
        ctx["kinds"] = KINDS
        try:
            y, m = map(int, request.args.get("m", "").split("-"))
        except ValueError:
            y, m = today.year, today.month
        ctx["ym"] = (y, m)
        ctx["pays"] = [pay(u, y, m) for u in users() if u.role == "staff"]
        ctx["item_reqs"] = ItemRequest.query.order_by(ItemRequest.at.desc()).limit(200).all()
        from .models import ExcludedItem
        ctx["excluded"] = ExcludedItem.query.order_by(ExcludedItem.at.desc()).all()
        ctx["notes"] = StaffNote.query.order_by(StaffNote.at.desc()).limit(200).all()
    elif name in ("Staff", "StaffShifts", "StaffPay", "StaffNotes", "StaffRequest", "StaffSupply", "StaffAccount"):
        advance_offers()
        ws = week_start(today)
        ctx["offers"] = StaffRequest.query.filter_by(status="offer", other_user=me.id).order_by(StaffRequest.day).all()
        mine = Shift.query.filter(Shift.user_id == me.id, Shift.day >= ws,
                                  Shift.day <= ws + timedelta(days=13)).order_by(Shift.day).all()
        ctx["my_shifts"] = mine
        ctx["today_shift"] = next((s for s in mine if s.day == today), None)
        ctx["today_entry"] = TimeEntry.query.filter_by(user_id=me.id, day=today).first()
        ctx["my_pay"] = pay(me, today.year, today.month, upto=today)
        # every fingerprint day from the 1st of the month (mohamad 18-12), newest first
        ctx["month_entries"] = TimeEntry.query.filter(TimeEntry.user_id == me.id, TimeEntry.day >= today.replace(day=1),
                                                      TimeEntry.day <= today).order_by(TimeEntry.day.desc()).all()
        ctx["month_hours"] = sum(e.hours for e in ctx["month_entries"] if e.status != "rejected")
        if name == "StaffShifts":
            ctx["oncall"] = oncall_upcoming()
        slots = {s.slot for s in mine if s.day == today}
        q = StaffNote.query.filter(
            ((StaffNote.target_kind == "user") & (StaffNote.target == str(me.id))) |
            ((StaffNote.target_kind == "slot") & (StaffNote.target.in_(slots or {"-"}))
             & ((StaffNote.day == today) | StaffNote.day.is_(None))))
        ctx["my_notes"] = q.order_by(StaffNote.at.desc()).limit(50).all()
        ctx["my_reqs"] = StaffRequest.query.filter_by(user_id=me.id).order_by(StaffRequest.at.desc()).limit(20).all()
        ctx["alt"] = {r.id: alt_days(me.id, today) for r in ctx["my_reqs"] if r.status == "nosub"}
        ctx["my_items"] = ItemRequest.query.filter_by(user_id=me.id).order_by(ItemRequest.at.desc()).limit(30).all()
        if name == "StaffRequest":
            from .models import ExcludedItem
            from .routes import _supply, _cut  # noqa
            sup = _supply()
            ctx["cut"] = _cut()
            from .routes import req_state
            from .models import OrderLine
            lines = OrderLine.query.filter(OrderLine.status != "cancelled").all()
            ctx["tz"] = timedelta(hours=3)
            ctx["rst"] = {r.id: req_state(r, ctx["cut"], lines) for r in ctx["my_items"]}
            ctx["moving"] = {r["no"] for r in sup["send"] + sup["back"] if r.get("req")}
            ctx["excluded"] = ExcludedItem.query.order_by(ExcludedItem.at.desc()).limit(100).all()
        ctx["names"] = {u.id: u.name for u in User.query.all()}
        ctx["kinds"], ctx["DAYS"], ctx["slots"] = KINDS, DAYS, SLOTS
        ctx["today"] = today
        others = [u for u in users() if u.id != me.id]
        ctx["subs"] = [u for u in others if u.kind == "بديل"]
        ctx["mates"] = others
        ctx["admins"] = [u for u in others if u.role == "admin" and u.registered]
        ctx["colleagues"] = [u for u in others if u.role != "admin" and u.registered]
        ctx["sent_notes"] = StaffNote.query.filter_by(by_id=me.id).order_by(StaffNote.at.desc()).limit(20).all()
        if name == "Staff":
            slot = ctx["today_shift"].slot if ctx["today_shift"] else None
            ctx["tasks"] = ShiftTask.query.filter_by(slot=slot).order_by(ShiftTask.id).all() if slot else []
            ctx["done"] = {t.task_id for t in TaskDone.query.filter_by(day=today).all()}
            from . import galaxy
            ctx["agents"] = galaxy.agents_list()
        if name == "StaffSupply":
            from .models import SupplyMark
            from .routes import _supply
            # the branch the employee works in today decides the list (fingerprint;
            # until it is linked, today's shift, else the employee's branch)
            br = ctx["today_shift"].slot.split()[0] if ctx["today_shift"] else (me.branch or "H2O")
            way = request.args.get("t") if me.role == "admin" and request.args.get("t") in ("send", "back") else \
                ("back" if br == "Pharmacity" else "send")
            marks = SupplyMark.query.filter_by(day=amman_now().date(), way=way).order_by(SupplyMark.at).all()
            seen = {m.medicine_no for m in marks}
            ctx["way"] = way
            ctx["todo"] = [r for r in _supply()[way] if r["no"] not in seen]
            ctx["done_rows"] = [m for m in marks if m.state == "done"]
            ctx["mine_done"] = [m for m in ctx["done_rows"] if m.user_id == me.id]
    return ctx


# ---- actions -------------------------------------------------------------------
def _back(name, **kw):
    return redirect(url_for("main.screen", name=name, **kw))


@sbp.route("/staff/employee", methods=["POST"])
@login_required
def employee_save():
    _admin()
    f = request.form
    try:
        if f.get("id"):
            u = db.session.get(User, int(f["id"])) or abort(404)
            if f.get("delete"):                    # mohamad 16-12: delete from PC settings
                if u.id == current_user.id:
                    raise ValueError
                # kept as "deleted" so his old hours, pay and messages stay readable;
                # gone from every list, can't log in, his phone is free to add again
                u.role, u.active, u.password_hash, u.invite_token = "deleted", False, None, None
                u.phone = ("x%d-%s" % (u.id, u.phone))[:20]
                db.session.commit()
                return _back("PCSettings")
            if f.get("phone") and f["phone"].strip() != u.phone:
                phone = f["phone"].strip()
                if User.query.filter_by(phone=phone).first():
                    raise ValueError
                u.phone = phone
        else:
            phone = f["phone"].strip()
            if not phone or User.query.filter_by(phone=phone).first():
                raise ValueError
            u = User(phone=phone, name=f["name"].strip(), invite_token=secrets.token_urlsafe(16))
            db.session.add(u)
        for k in ("name", "branch", "role", "kind"):
            if f.get(k):
                setattr(u, k, f[k].strip())
        if f.get("rate"):
            u.rate = float(f["rate"].replace(",", "."))
        if "sub_order" in f:
            u.sub_order = int(f["sub_order"]) if f["sub_order"].strip() else None
        if "active" in f:
            u.active = f["active"] == "1"
        if f.get("reinvite"):
            u.invite_token = secrets.token_urlsafe(16)
        for k in ("fp_no", "fp_no2"):            # "44 · name" picked from the device list
            if k in f:
                setattr(u, k, f[k].split("·")[0].strip()[:12] or None)
        if "def_slot" in f:
            u.def_slot = f["def_slot"] if f["def_slot"] in SLOTS else None
        if f.get("grp_sent"):                                  # the employee's groups (topic members)
            from .models import Topic
            db.session.flush()
            on = set(f.getlist("grp"))
            staff_ids = [x.id for x in User.query.filter_by(role="staff", active=True)]
            for t in Topic.query.all():
                mem = [int(m) for m in (t.members or "").split(",") if m.isdigit()]
                if str(t.id) in on and mem and u.id not in mem:
                    mem.append(u.id)
                elif str(t.id) not in on:
                    mem = [m for m in (mem or staff_ids) if m != u.id]
                    if not mem:
                        mem = [0]                              # nobody but the management
                t.members = ",".join(map(str, mem))[:500] or None
        db.session.commit()
    except (ValueError, KeyError):
        db.session.rollback()
        flash("تأكد من الاسم والتلفون (التلفون لازم ما يكون مكرر)")
    return _back("PCSettings")


@sbp.route("/staff/task", methods=["POST"])
@login_required
def task_save():
    """Admin: add/remove a shift task. Staff: tick a task done today."""
    f = request.form
    if f.get("act") == "tick":
        t = int(f["id"])
        d = TaskDone.query.filter_by(task_id=t, day=date.today()).first()
        if d:
            db.session.delete(d)
        else:
            db.session.add(TaskDone(task_id=t, day=date.today(), user_id=current_user.id))
        db.session.commit()
        return _back("Staff")
    _admin()
    if f.get("act") == "del":
        ShiftTask.query.filter_by(id=int(f["id"])).delete()
    elif f.get("text", "").strip() and f.get("slot") in SLOTS:
        db.session.add(ShiftTask(slot=f["slot"], text=f["text"].strip()[:160]))
    db.session.commit()
    return redirect(url_for("main.screen", name="PCSettings", sec="tasks"))


def _oncall_day(v, last):
    """A cell of the date column: a real date, an Excel day number, or text like
    5/1/2027, 2027-01-05 or 05-01-2027. Empty (merged cells) keeps the row above's day."""
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, (int, float)) and 30000 < v < 80000:
        return date(1899, 12, 30) + timedelta(days=int(v))
    t = str(v or "").strip().split(" ")[0]
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d.%m.%Y", "%Y/%m/%d", "%d/%m/%y"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            pass
    return last


def oncall_parse(name, data):
    """Rows (day, pharmacy, phone, area) of the Friday on-call sheet. The header row is
    found by its words (تاريخ/يوم, صيدلية/اسم, هاتف/تلفون/رقم, منطقة/عنوان), in any order."""
    if name.lower().endswith(".csv"):
        import csv, io
        rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig", "replace"))))
    else:
        if name.lower().endswith(".xls"):
            import xlrd
            sh = xlrd.open_workbook(file_contents=data).sheet_by_index(0)
            rows = [sh.row_values(i) for i in range(sh.nrows)]
        else:
            import io, openpyxl
            rows = [list(r) for r in openpyxl.load_workbook(io.BytesIO(data), data_only=True).active.iter_rows(values_only=True)]
    keys = {"day": ("تاريخ", "التاريخ", "اليوم", "date", "day"),
            "pharmacy": ("صيدلي", "اسم", "pharmacy", "name"),
            "phone": ("هاتف", "تلفون", "تليفون", "موبايل", "رقم", "phone", "tel", "mobile"),
            "area": ("منطق", "عنوان", "موقع", "حي", "area", "address", "location")}
    for hi, r in enumerate(rows[:15]):
        h = [str(c or "").strip().lower() for c in r]
        col = {k: next((i for i, c in enumerate(h) if c and any(w in c for w in ws)), None) for k, ws in keys.items()}
        if col["pharmacy"] is not None and col["day"] is not None:
            break
    else:
        return []
    out, last = [], None

    def cell(r, k):
        i = col[k]
        v = r[i] if i is not None and i < len(r) else ""
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        return str(v or "").strip()
    for r in rows[hi + 1:]:
        if not any(str(c or "").strip() for c in r):
            continue
        last = _oncall_day(r[col["day"]] if col["day"] < len(r) else "", last)
        ph = cell(r, "pharmacy")
        if last and ph:
            phone = cell(r, "phone")
            out.append((last, ph, ("0" + phone) if phone.isdigit() and len(phone) == 9 else phone, cell(r, "area")))
    return out


def oncall_upcoming(today=None, fridays=2):
    """The next on-call Fridays (today included), each with its pharmacies."""
    today = today or date.today()
    days = sorted({d for (d,) in db.session.query(OnCall.day).filter(OnCall.day >= today)})[:fridays]
    rows = OnCall.query.filter(OnCall.day.in_(days or [date(1900, 1, 1)])).order_by(OnCall.day, OnCall.id).all()
    return [(d, [r for r in rows if r.day == d]) for d in days]


@sbp.route("/staff/oncall", methods=["POST"])
@login_required
def oncall_upload():
    """Replace the on-call days found in the uploaded sheet (other days stay)."""
    _admin()
    f = request.files.get("file")
    if request.form.get("clear"):
        OnCall.query.delete()
        db.session.commit()
        flash("انمسحت المناوبات")
        return _back("PCSettings", sec="hol")
    try:
        rows = oncall_parse(f.filename, f.read()) if f and f.filename else []
    except Exception:
        rows = []
    if not rows:
        flash("ما قدرت أقرأ الملف: لازم يكون فيه عمود تاريخ وعمود اسم الصيدلية")
        return _back("PCSettings", sec="hol")
    days = {d for d, *_ in rows}
    OnCall.query.filter(OnCall.day.in_(days)).delete(synchronize_session=False)
    for d, ph, tel, area in rows:
        db.session.add(OnCall(day=d, pharmacy=ph[:160], phone=tel[:80], area=area[:160]))
    db.session.commit()
    flash("انحفظت %d صيدلية مناوبة على %d يوم" % (len(rows), len(days)))
    return _back("PCSettings", sec="hol")


@sbp.route("/staff/holiday", methods=["POST"])
@login_required
def holiday_save():
    _admin()
    f = request.form
    try:
        d = date.fromisoformat(f["day"])
        if f.get("delete"):
            Holiday.query.filter_by(day=d).delete()
        else:
            db.session.merge(Holiday(day=d, name=f.get("name", "").strip()))
        db.session.commit()
    except (ValueError, KeyError):
        flash("اختار التاريخ")
    return _back("PCSettings")


@sbp.route("/join/<token>", methods=["GET", "POST"])
def join(token):
    """Sign-up link sent on WhatsApp: the employee picks a password once."""
    from flask import render_template
    from flask_login import login_user
    u = User.query.filter_by(invite_token=token).first()
    if not u:
        return render_template("login.html", error="الرابط مش صالح أو انستخدم. اطلب رابط جديد.")
    error = None
    if request.method == "POST":
        pw = request.form.get("password", "")
        if len(pw) < 6:
            error = "كلمة السر ٦ أحرف على الأقل"
        elif pw != request.form.get("password2", ""):
            error = "كلمتين السر مش متطابقات"
        else:
            u.set_password(pw)
            u.invite_token = None
            db.session.commit()
            login_user(u, remember=True)
            return redirect(url_for("main.home"))
    return render_template("join.html", user=u, error=error)


@sbp.route("/staff/shift", methods=["POST"])
@login_required
def shift_save():
    _admin()
    f = request.form
    ws = f.get("w", "")
    try:
        if f.get("copy"):
            w = date.fromisoformat(ws)
            prev = Shift.query.filter(Shift.day >= w - timedelta(days=7), Shift.day < w).all()
            have = {(s.day, s.slot) for s in Shift.query.filter(Shift.day >= w, Shift.day < w + timedelta(days=7))}
            for s in prev:
                d = s.day + timedelta(days=7)
                if (d, s.slot) not in have and d not in holidays():
                    db.session.add(Shift(day=d, slot=s.slot, user_id=s.replaces or s.user_id,
                                         start=s.start, end=s.end))
            if not prev:                                       # nothing last week: use each employee's default shift
                times = slot_times()
                for u in User.query.filter(User.active.is_(True), User.def_slot.isnot(None)).order_by(User.id):
                    for i in range(7):
                        d = w + timedelta(days=i)
                        if (d, u.def_slot) not in have and d not in holidays():
                            have.add((d, u.def_slot))
                            st, en = times.get(u.def_slot, ("08:00", "14:00"))
                            db.session.add(Shift(day=d, slot=u.def_slot, user_id=u.id, start=st, end=en))
        else:
            d = date.fromisoformat(f["day"])
            s = Shift.query.filter_by(day=d, slot=f["slot"]).first()
            if not f.get("user_id"):
                if s:
                    db.session.delete(s)
            else:
                uid = int(f["user_id"])
                if not s:
                    s = Shift(day=d, slot=f["slot"], user_id=uid)
                    db.session.add(s)
                elif s.user_id != uid and not s.replaces:
                    s.replaces = s.user_id                  # substitute keeps who they replace
                s.user_id = uid
                if s.replaces == uid:
                    s.replaces = None
                dst, den = slot_times().get(s.slot, ("08:00", "14:00"))
                s.start = f.get("start") or s.start or dst
                s.end = f.get("end") or s.end or den
        db.session.commit()
    except (ValueError, KeyError):
        db.session.rollback()
        flash("في خانة ناقصة")
    return _back("PCStaff", w=ws)


@sbp.route("/staff/decide", methods=["POST"])
@login_required
def decide():
    """Approve / reject a request or a time entry."""
    _admin()
    f = request.form
    ok = f.get("ok") == "1"
    if f.get("time_id"):
        e = db.session.get(TimeEntry, int(f["time_id"])) or abort(404)
        e.status = "approved" if ok else "rejected"
    else:
        r = db.session.get(StaffRequest, int(f["req_id"])) or abort(404)
        r.status = "approved" if ok else "rejected"
        if ok and r.kind == "leave" and r.other_user:
            for s in Shift.query.filter_by(day=r.day, user_id=r.user_id).all():
                s.replaces, s.user_id = r.user_id, r.other_user
        if ok and r.kind == "swap" and r.other_user:
            for s in Shift.query.filter_by(day=r.day, user_id=r.user_id).all():
                s.user_id = r.other_user
        if ok and r.kind == "punch" and r.text:
            e = TimeEntry.query.filter_by(user_id=r.user_id, day=r.day).first() or \
                TimeEntry(user_id=r.user_id, day=r.day)
            parts = r.text.split("-")
            if len(parts) == 2:
                e.time_in, e.time_out = parts[0].strip(), parts[1].strip()
            e.status = "approved"
            db.session.add(e)
    db.session.commit()
    return _back("PCStaff", tab=f.get("tab", "shifts"))


@sbp.route("/staff/adjust", methods=["POST"])
@login_required
def adjust():
    _admin()
    f = request.form
    try:
        db.session.add(PayAdjust(user_id=int(f["user_id"]), day=date.fromisoformat(f["day"]),
                                 amount=float(f["amount"]), note=f.get("note", "")))
        db.session.commit()
    except (ValueError, KeyError):
        flash("في خانة ناقصة")
    return _back("PCStaff", tab="pay", m=f.get("m", ""))


@sbp.route("/staff/item", methods=["POST"])
@login_required
def item_status():
    _admin()
    r = db.session.get(ItemRequest, int(request.form["id"])) or abort(404)
    if request.form.get("status") in ("open", "ordered", "arrived", "closed"):
        if request.form["status"] == "arrived" and r.status != "arrived" and r.user_id:
            _note("user", r.user_id, "الصنف اللي طلبته وصل ✓ %s" % (r.name_text or ""))   # agreement §3
        r.status = request.form["status"]
        db.session.commit()
    return _back("PCStaff", tab="items")


@sbp.route("/staff/exclude/remove", methods=["POST"])
@login_required
def exclusion_remove():
    _admin()
    from .models import ExcludedItem
    ExcludedItem.query.filter_by(id=int(request.form["id"])).delete()
    db.session.commit()
    return _back("PCStaff", tab="items")


@sbp.route("/staff/note", methods=["POST"])
@login_required
def note():
    """Admin -> slot/employee, or employee -> admin / next shift."""
    from . import attach
    f = request.form
    text = f.get("text", "").strip()
    has = any(x.filename for x in request.files.getlist("att"))
    if text or has:
        kind = f.get("target_kind", "admin")
        if kind not in ("admin", "slot", "user"):
            kind = "admin"
        day = None
        if kind == "slot":
            try:
                day = date.fromisoformat(f.get("day", ""))
            except ValueError:
                day = amman_now().date()
        n = StaffNote(target_kind=kind, target=f.get("target", ""), text=text or "📎", day=day,
                      by_id=current_user.id)
        db.session.add(n)
        db.session.flush()
        if attach.save("staff_note", n.id, current_user.id) < 0:
            flash("انحفظت الملاحظة، بس المرفقات لسا مش جاهزة (قرص التخزين)")
        db.session.commit()
    return _back(f.get("back", "StaffNotes"), tab=f.get("tab", ""))


@sbp.route("/staff/note/read", methods=["POST"])
@login_required
def note_read():
    n = db.session.get(StaffNote, int(request.form["id"])) or abort(404)
    mine = (n.target_kind == "admin" and current_user.role == "admin") or n.target_kind == "slot" \
        or (n.target_kind == "user" and n.target == str(current_user.id))
    if mine and not n.read_at:
        n.read_at = datetime.utcnow()
        db.session.commit()
    return _back("PCStaff" if n.target_kind == "admin" else request.form.get("back") or "StaffNotes",
                 tab="notes" if n.target_kind == "admin" else "")


@sbp.route("/staff/me", methods=["POST"])
@login_required
def me_action():
    """Employee actions from the phone: time in/out, requests, item requests."""
    f = request.form
    act = f.get("act")
    today = date.today()
    try:
        if act in ("in", "out"):
            e = TimeEntry.query.filter_by(user_id=current_user.id, day=today).first()
            if not e:
                e = TimeEntry(user_id=current_user.id, day=today)
                db.session.add(e)
            now = (datetime.utcnow() + timedelta(hours=3)).strftime("%H:%M")   # Amman
            if act == "in":
                e.time_in = f.get("time") or now
            else:
                e.time_out = f.get("time") or now
            e.status = "pending"
        elif act == "request":
            kind = f["kind"]
            if kind not in KINDS:
                raise ValueError
            r = StaffRequest(
                user_id=current_user.id, kind=kind,
                day=date.fromisoformat(f.get("day") or today.isoformat()),
                amount=float(f["amount"]) if f.get("amount") else None,
                text=f.get("text", "").strip(),
                other_user=int(f["other_user"]) if f.get("other_user") else None)
            db.session.add(r)
            if kind == "leave":
                route_leave(r)
            elif kind == "swap":
                if not r.other_user:
                    raise ValueError
                r.status = "offer"          # the colleague agrees first
        elif act in ("answer", "escalate", "move"):
            r = db.session.get(StaffRequest, int(f["req_id"])) or abort(404)
            names = {u.id: u.name for u in User.query.all()}
            if act == "answer":
                if r.status != "offer" or r.other_user != current_user.id:
                    abort(403)
                ok = f.get("ok") == "1"
                d = r.day.strftime("%d/%m")
                if r.kind == "leave" and ok:
                    for sh in Shift.query.filter_by(day=r.day, user_id=r.user_id).all():
                        sh.replaces, sh.user_id = r.user_id, current_user.id
                    r.status = "approved"
                    _note("admin", None, "إجازة: %s رح يغطي %s يوم %s" % (current_user.name, names.get(r.user_id, ""), d))
                    _note("user", r.user_id, "إجازتك يوم %s انقبلت ✓ البديل: %s" % (d, current_user.name))
                elif r.kind == "leave":
                    r.tried = ",".join(filter(None, [r.tried, str(current_user.id)]))
                    route_leave(r)
                elif ok:   # swap: the colleague takes my shift that day
                    for sh in Shift.query.filter_by(day=r.day, user_id=r.user_id).all():
                        sh.user_id = current_user.id
                    r.status = "approved"
                    _note("admin", None, "تبديل شفت: %s أخذ شفت %s يوم %s" % (current_user.name, names.get(r.user_id, ""), d))
                    _note("user", r.user_id, "%s وافق على التبديل يوم %s ✓" % (current_user.name, d))
                else:
                    r.status = "rejected"
                    _note("user", r.user_id, "%s ما وافق على التبديل يوم %s" % (current_user.name, d))
            else:
                if r.user_id != current_user.id or r.status != "nosub":
                    abort(403)
                if act == "escalate":
                    r.status = "pending"        # last step: the admin decides
                else:
                    r.day, r.tried = date.fromisoformat(f["day"]), None
                    route_leave(r)
        elif act == "offdays":
            current_user.off_days = ",".join(sorted(set(f.getlist("off")) & {str(i) for i in range(7)}))
        elif act == "exclude":
            from .models import ExcludedItem
            no = (f.get("medicine_no") or "").strip()
            br = f.get("branch") if f.get("branch") in ("H2O", "Pharmacity") else current_user.branch
            if not no:
                raise ValueError
            if not ExcludedItem.query.filter_by(medicine_no=no, branch=br).first():
                reason = " · ".join(x for x in (f.get("reason", "").strip(), f.get("note", "").strip()[:100]) if x)
                db.session.add(ExcludedItem(medicine_no=no, name=f.get("name", "").strip()[:160], branch=br,
                                            reason=reason or None, user_id=current_user.id))
        elif act == "item":
            name = f.get("name", "").strip()
            if not name:
                raise ValueError
            from . import attach
            ir = (ItemRequest(user_id=current_user.id, branch=current_user.branch,
                                       medicine_no=f.get("medicine_no") or None, name_text=name,
                                       qty=int(f.get("qty") or 1), urgent=f.get("urgent") == "1",
                                       mode="custom" if f.get("mode") == "custom" else "regular",
                                       customer=f.get("customer", "").strip() or None,
                                       phone=f.get("phone", "").strip()[:30] or None,
                                       note=f.get("note", "").strip()[:300] or None))
            db.session.add(ir)
            db.session.flush()
            if attach.save("item_req", ir.id, current_user.id) < 0:
                flash("المرفقات لسا مش جاهزة (قرص التخزين)")
        elif act == "item_edit":
            from .routes import req_state
            r = db.session.get(ItemRequest, int(f["id"]))
            if not r or r.user_id != current_user.id or req_state(r)["locked"]:
                flash("الطلب انطلب من الإدارة، ما بينعدل")
                return _back(f.get("back", "StaffRequest"))
            if f.get("del"):
                db.session.delete(r)
            else:
                r.mode = "custom" if f.get("mode") == "custom" else "regular"
                r.qty = max(1, int(f.get("qty") or 1))
                r.urgent = f.get("urgent") == "1"
                r.phone = f.get("phone", "").strip()[:30] or None
                r.note = f.get("note", "").strip()[:300] or None
                from . import attach
                if attach.save("item_req", r.id, current_user.id) < 0:
                    flash("المرفقات لسا مش جاهزة (قرص التخزين)")
        if act in ("item", "item_edit") and f.get("urgent") == "1" and not f.get("del"):
            from .models import CutItem
            no = f.get("medicine_no") if act == "item" else r.medicine_no
            c = db.session.get(CutItem, no) if no else None
            if c and c.until:            # an urgent request ends a postponement (not an N/A) (mohamad 15-12)
                db.session.delete(c)
        db.session.commit()
        flash("انحفظ ✓")
    except (ValueError, KeyError):
        db.session.rollback()
        flash("في خانة ناقصة")
    return _back(f.get("back", "Staff"))


@sbp.route("/staff/supply", methods=["POST"])
@login_required
def supply_mark():
    """Transfer list: done / changed quantity / deleted (with reason) / undo."""
    from .models import SupplyMark
    f = request.form
    today = amman_now().date()
    way = f.get("way") if f.get("way") in ("send", "back") else abort(400)
    no = (f.get("no") or "").strip() or abort(400)
    m = SupplyMark.query.filter_by(day=today, way=way, medicine_no=no).first()
    if f.get("act") == "undo":
        if m and (m.user_id == current_user.id or current_user.role == "admin"):
            db.session.delete(m)
    else:
        if m is None:
            m = SupplyMark(day=today, way=way, medicine_no=no)
            db.session.add(m)
        plan = int(float(f.get("plan") or 0))
        try:
            qty = int(float(f.get("qty") or plan))
        except ValueError:
            qty = plan
        m.name, m.plan, m.user_id = f.get("name", "")[:160], plan, current_user.id
        m.state = "deleted" if f.get("act") == "del" else "done"
        m.qty = 0 if m.state == "deleted" else qty
        m.reason = (f.get("reason") or "").strip()[:200] or None
        if (m.state == "deleted" or m.qty != plan) and not m.reason:
            db.session.rollback()
            flash("اكتب السبب")
            return redirect(url_for("main.screen", name="StaffSupply"))
    db.session.commit()
    return redirect(url_for("main.screen", name="StaffSupply"))


@sbp.route("/staff/supply/print")
@login_required
def supply_print():
    """The employee's done lines for the day, to print / save as PDF."""
    from flask import render_template
    from .models import SupplyMark
    today = amman_now().date()
    rows = SupplyMark.query.filter_by(day=today, user_id=current_user.id, state="done").order_by(SupplyMark.at).all()
    way = rows[0].way if rows else "send"
    return render_template("print_supply.html", rows=rows, today=today, way=way, user=current_user)


def apply_fingerprints(days=10):
    """Fingerprint device punches (sync table FP_LOG: USER_ID, TS "YYYY-MM-DD HH:MM:SS")
    become each employee's day: first punch = in, last = out. Device days are
    approved and replace what was typed from the phone for that day.
    Covers the whole current month (mohamad 18-12: each employee sees his days
    from the 1st), and at least the last `days` days around the month's start."""
    from datetime import datetime
    from .models import GalaxyRow
    by_fp = {}                          # (branch, device number) -> employee; any employee may work in either branch
    for u in User.query.filter(db.or_(User.fp_no.isnot(None), User.fp_no2.isnot(None))):
        by_fp[("H2O", u.fp_no)] = by_fp[("Pharmacity", u.fp_no2)] = u.id
    today = date.today()
    since = min(today - timedelta(days=days), today.replace(day=1)).isoformat()
    punches = {}
    for (d,) in db.session.query(GalaxyRow.data).filter(GalaxyRow.source_table == "FP_LOG"):
        uid, ts = by_fp.get((d.get("BRANCH") or "H2O", str(d.get("USER_ID") or "").strip())), str(d.get("TS") or "")
        if uid and ts[:10] >= since:
            punches.setdefault((uid, ts[:10]), []).append(ts[11:16])
    for (uid, day), ts in punches.items():
        ts.sort()
        dd = datetime.strptime(day, "%Y-%m-%d").date()
        e = TimeEntry.query.filter_by(user_id=uid, day=dd).first() or TimeEntry(user_id=uid, day=dd)
        e.time_in, e.time_out, e.status = ts[0], (ts[-1] if len(ts) > 1 else None), "approved"
        db.session.add(e)
    db.session.commit()
    return len(punches)
