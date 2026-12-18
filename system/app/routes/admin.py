"""Admin phone data, home tasks, late orders."""
from .base import *  # noqa: F401,F403  (bp, db, flask helpers, models used everywhere)


def _drafts():
    from ..models import OrderLine, Setting
    groups = {}
    drafts = OrderLine.query.filter_by(status="draft").order_by(OrderLine.wh, OrderLine.name).all()
    for l in drafts:
        l.wa = "%s × %d%s" % (l.wh_name or l.name, l.qty, (" (+%s)" % l.bonus) if l.bonus else "")
        groups.setdefault(l.wh, []).append(l)
    reps = {k[4:]: v for k, v in db.session.query(Setting.key, Setting.value).filter(Setting.key.like("rep:%"))}
    return sorted(groups.items()), len(drafts), reps


def _agent_bonus():
    """{agent: {item: last AGENT_BONUS row}} (built once per sync)."""
    from .. import galaxy
    # a later invoice from the same agent with at least the deal's count and no
    # bonus means the deal is over (mohamad 10-12, Hylo-Gel: 1+1 once, then none)
    later = {}
    for d in galaxy._rows("PURCHASE_LINES"):
        if galaxy._num(d.get("BONUS")) == 0:
            k = (galaxy._no(d), str(d.get("MEDICINE_NO")))
            later.setdefault(k, []).append((str(d.get("INVOICE_DATE") or "")[:10], galaxy._num(d.get("QTY_IMPORT"))))
    out = {}
    for d in galaxy._rows("AGENT_BONUS"):
        k = (galaxy._no(d), str(d.get("MEDICINE_NO")))
        bd, bq = str(d.get("BONUS_DATE") or ""), galaxy._num(d.get("BONUS_QTY"))
        if any(dt > bd and q >= bq for dt, q in later.get(k, [])):
            continue
        out.setdefault(k[0], {})[k[1]] = d
    return out


def _admin_ctx(name):
    """Data for the admin phone screens."""
    from datetime import date
    from .. import galaxy
    ctx = {}
    a = request.args.get("a", "")
    if name == "AdminHome":
        ctx.update(_home_cards())
    elif name == "Admin":
        short = _with_requests(galaxy.cached(galaxy.shortages))
        n = {g["agent"]: len(g["rows"]) for g in short}
        sups = galaxy.suppliers()
        for x in sups:
            x["short"] = n.get(x["no"], 0)
        from ..models import SupplierNote
        oth = dict(galaxy.cached(galaxy.other_counts))
        for (ag, k) in db.session.query(SupplierNote.agent_no, db.func.count()).filter(
                db.or_(SupplierNote.done.is_(None), SupplierNote.done.is_(False)),
                db.or_(SupplierNote.by_id.is_(None), SupplierNote.by_id != current_user.id)).group_by(SupplierNote.agent_no):
            oth[ag] = oth.get(ag, 0) + k
        for x in sups:
            x["other"] = oth.get(x["no"], 0)
        ctx["sups"] = sorted(sups, key=lambda x: (-x["short"], -x["other"], x["name"]))
        ctx["urgent"] = [dict(x, agent=g["agent"], agent_name=g["name"]) for g in short for x in g["rows"] if x["urgent"]]
        from ..models import ItemRequest, User as U
        ctx["new_items"] = ItemRequest.query.filter(ItemRequest.medicine_no.is_(None), ItemRequest.status == "open").order_by(ItemRequest.at).all()
        ctx["staff_names"] = {u.id: u.name for u in U.query.all()}
        ctx["drafts_count"] = _drafts()[1]
        from .. import orders as _o
        ctx["order_rem"] = _o.reminders()
    elif name == "AdminSupplier":
        from .. import matching, orders as _o
        from ..models import SupplierNote
        tab = request.args.get("tab", "short")
        det = galaxy.supplier_detail(a) if a else None
        ctx.update(tab=tab, det=det, a=a, focus=request.args.get("focus", ""))
        if det:
            short = _with_requests(galaxy.cached(galaxy.shortages))
            g = next((g for g in short if g["agent"] == a), None)
            ctx["rows"] = g["rows"] if g else []
            ctx["cut_rows"] = [c for c in _cut().values() if c.agent_no == a]
            ctx["agent_name"] = det["name"]
            from .. import pricelists
            ctx["wh_show"] = {w.name: (w.show if w.show is not None else pricelists.SHOW_DEFAULT).split(",")
                              for w in matching.warehouses(active_only=False)}
            notes = SupplierNote.query.filter_by(agent_no=a).order_by(SupplierNote.at.desc()).limit(100).all()
            notes.sort(key=lambda n: bool(n.done))          # open ones first
            wh, exp = galaxy.cached(galaxy.supplier_stock, a)     # Galaxy-only: kept until the next sync
            rets = galaxy.cached(galaxy.pending_returns, a)
            ctx.update(notes=notes, wh=wh, exp=exp, rets=rets)
            ctx["counts"] = {"short": len(ctx["rows"]), "notes": sum(1 for n in notes if not n.done and n.by_id != current_user.id),
                             "dmg": len(wh), "ret": len(rets)}
            if tab == "short" and ctx["rows"]:
                ctx["offers"], _s = matching.offers_and_suggestions(short)
                ctx["ab"] = galaxy.cached(_agent_bonus).get(a, {})
    elif name == "AdminStatement":
        ctx["det"] = galaxy.supplier_detail(a) if a else None
    elif name == "AdminReturns":
        names = dict(galaxy.agents_list())
        rets = []
        for d in galaxy._rows("RETURN_DEBIT_VOUCHER_TIT"):
            if str(d.get("RETURN_FLAG")) != "0" or (a and galaxy._no(d) != a):
                continue
            dt = str(d.get("RETURN_DATE") or "")[:10]
            try:
                days = (date.today() - date.fromisoformat(dt)).days
            except ValueError:
                days = ""
            rets.append({"agent": names.get(galaxy._no(d), galaxy._no(d)), "date": dt, "days": days,
                         "number": d.get("RETURN_VOU_NO"), "total": galaxy._num(d.get("TOTAL_VOUCHER")),
                         "branch": "Pharmacity" if str(d.get("COST_CENTER")) == "1" else "H2O"})
        ctx["rets"] = sorted(rets, key=lambda r: r["date"])
        ctx["ret_name"] = names.get(a, "")
        from ..models import Setting
        ctx["reps"] = {st.key[4:]: st.value for st in Setting.query.filter(Setting.key.like("rep:%"))}
    elif name == "AdminOrders":
        from .. import orders as _o
        _d, _n, ctx["reps"] = _drafts()
        ctx["drafts"], ctx["arrivals"] = _o.drafts(), _o.sent_orders()
    elif name in ("AdminNotes", "AdminDamaged"):
        from ..models import SupplierNote
        names = dict(galaxy.agents_list())
        ctx["a"], ctx["sup_name"], ctx["sup_names"] = a, names.get(a, ""), names
        if name == "AdminNotes":
            q = SupplierNote.query
            if a:
                q = q.filter_by(agent_no=a)
            ctx["notes"] = q.order_by(SupplierNote.at.desc()).limit(100).all()
        elif a:
            ctx["wh"], ctx["exp"] = galaxy.cached(galaxy.supplier_stock, a)
    elif name == "AdminCheques":
        from .. import cheques as chq
        from ..models import Cheque
        allc = Cheque.query.all()
        ctx["bank"] = chq.bank_balance()
        ctx["days"], ctx["short_from"] = chq.day_by_day(allc, ctx["bank"])
        from datetime import date as _dt
        ctx["ob_days"] = chq.obligation_days(_dt.today(), max([d["day"] for d in ctx["days"]] + [_dt.today()]))
        by = {}
        for c in allc:
            if c.status in chq.OPEN:
                by.setdefault(chq.bank_day(c.due_date), []).append(c)
        ctx["by_day"] = by
        ctx["today"] = _dt.today()
        ctx["sup_names"] = {s[0]: s[1] for s in galaxy.agents_list()}
        ctx["DAYS_AR"] = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
    elif name == "AdminStaff":
        from ..models import TimeEntry, StaffRequest
        from ..staff import week_grid, week_start, oncall_upcoming, DAYS
        today = date.today()
        ctx["oncall"], ctx["DAYS"] = oncall_upcoming(), DAYS
        users = {u.id: u for u in User.query.all()}
        ctx["on_now"] = [(e, users[e.user_id]) for e in TimeEntry.query.filter_by(day=today).all()
                         if e.time_in and not e.time_out and e.user_id in users]
        ctx["grid"] = week_grid(week_start(today))
        from ..models import ShiftTask, TaskDone
        done = {t.task_id for t in TaskDone.query.filter_by(day=today)}
        tasks = {}
        for t in ShiftTask.query.all():
            tasks.setdefault(t.slot, []).append(t.id in done)
        ctx["tasks_today"] = sorted((k, sum(v), len(v)) for k, v in tasks.items())
        ctx["pending_n"] = StaffRequest.query.filter_by(status="pending").count() + \
            TimeEntry.query.filter_by(status="pending").count()
    return ctx


DAYS_AR = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]


def _home_cards():
    """Admin phone home (mohamad 18-12): one card per section with what needs him,
    and the alerts behind the bell. Only counts and sums: every list stays in its screen."""
    from datetime import date, timedelta
    from .. import galaxy, insurance, community, cheques as chq, orders as _o
    from ..models import (Cheque, HomeTask, ItemRequest, OrderLine, StaffRequest, TimeEntry,
                          SupplierNote, ShiftTask, TaskDone, InsPayment)
    today = date.today()
    short = _with_requests(galaxy.cached(galaxy.shortages))
    rem = _o.reminders()
    sup = {"n": len(short), "rows": sum(len(g["rows"]) for g in short),
           "urgent": sum(1 for g in short for x in g["rows"] if x["urgent"]),
           "new": ItemRequest.query.filter(ItemRequest.medicine_no.is_(None), ItemRequest.status == "open").count(),
           "drafts": OrderLine.query.filter_by(status="draft").count(),
           "notes": SupplierNote.query.filter(db.or_(SupplierNote.done.is_(None), SupplierNote.done.is_(False)),
                                              db.or_(SupplierNote.by_id.is_(None), SupplierNote.by_id != current_user.id)).count()}
    # cheques are planned by the month (mohamad 18-12): next day with cheques, its sum, the month's total
    first = today.replace(day=1)
    nxt = (first + timedelta(days=32)).replace(day=1)
    openc = Cheque.query.filter(Cheque.status.in_(chq.OPEN)).all()
    days = {}
    for c in openc:
        days.setdefault(chq.bank_day(c.due_date), []).append(c)
    month = [c for d, cs in days.items() if first <= d < nxt for c in cs]
    ahead = sorted(d for d in days if d >= today)
    late = [c for d, cs in days.items() if d < today for c in cs]
    _days, short_from = chq.day_by_day(openc, chq.bank_balance())
    chk = {"month_sum": sum(c.amount for c in month), "month_n": len(month),
           "next_day": ahead[0] if ahead else None,
           "next_sum": sum(c.amount for c in days[ahead[0]]) if ahead else 0,
           "next_n": len(days[ahead[0]]) if ahead else 0,
           "late_n": len(late), "late_sum": sum(c.amount for c in late), "short_from": short_from}
    lastp = InsPayment.query.order_by(InsPayment.day.desc(), InsPayment.id.desc()).first()
    ins = {"late": insurance.late_count(), "last": lastp}
    groups = [g for g in community.screen_ctx("Community")["groups"] if g["last"]]
    com = {"unread": sum(g["unread"] for g in groups), "top": groups[:2]}
    users = {u.id: u for u in User.query.filter_by(active=True)}
    on = [users[e.user_id].name for e in TimeEntry.query.filter_by(day=today)
          if e.time_in and not e.time_out and e.user_id in users]
    done = {t.task_id for t in TaskDone.query.filter_by(day=today)}
    tasks = ShiftTask.query.all()
    stf = {"on": on, "pending": StaffRequest.query.filter_by(status="pending").count()
           + TimeEntry.query.filter_by(status="pending").count(),
           "tasks_done": sum(1 for t in tasks if t.id in done), "tasks_n": len(tasks)}
    ht = HomeTask.query.filter_by(done=False).order_by(HomeTask.at).all()
    names = dict(galaxy.agents_list()) if ht else {}
    # the bell: each line says what is waiting and opens the screen where it is done
    al = [("طلبية %s ما تأكدت من %s" % (r["wh"], r["date"].strftime("%d/%m")) if r["kind"] == "draft"
           else "طلبية %s تأكدت %s وما وصلت" % (r["wh"], r["date"].strftime("%d/%m")), "AdminOrders") for r in rem]
    if sup["urgent"]:
        al.append(("أصناف مستعجلة: %d" % sup["urgent"], "Admin"))
    if sup["new"]:
        al.append(("أصناف جديدة مطلوبة: %d" % sup["new"], "Admin"))
    if chk["late_n"]:
        al.append(("شيكات تاريخها فات وما انصرفت: %d" % chk["late_n"], "AdminCheques"))
    if short_from:
        al.append(("الرصيد ما بيكفي من %s" % short_from[0].strftime("%d/%m"), "AdminCheques"))
    if ins["late"]:
        al.append(("تأمين متأخر أكثر من شهرين: %d" % ins["late"], "AdminInsurance"))
    if stf["pending"]:
        al.append(("طلبات موظفين بتستناك: %d" % stf["pending"], "AdminStaff"))
    return {"sup": sup, "chk": chk, "ins": ins, "com": com, "stf": stf, "htasks": ht, "task_names": names,
            "alerts": al, "DAYS_AR": DAYS_AR, "today": today}


def _late_orders():
    try:
        from .. import orders
        return orders.late_count()
    except Exception:   # never break the home screen over this count
        return 0


@bp.route("/home/task", methods=["POST"])
@login_required
def home_task():
    """Admin phone -> PC home note (edit / print cheque, review account); or mark one done."""
    if current_user.role != "admin":
        abort(403)
    from ..models import HomeTask
    f = request.form
    if f.get("done"):
        t = db.session.get(HomeTask, int(f["done"])) or abort(404)
        t.done = True
        db.session.commit()
        return redirect(url_for("main.screen", name="AdminHome" if f.get("back") == "AdminHome" else "Main"))
    if f.get("kind") in ("تعديل شيك", "طباعة شيك", "مراجعة الحساب"):
        db.session.add(HomeTask(kind=f["kind"], agent_no=f.get("a") or None, text=(f.get("pre", "") + (f.get("text") or ""))[:300],
                                by=current_user.name))
        db.session.commit()
        flash("تمت الإضافة للمهام ✓")
    if f.get("back") == "AdminSupplier":
        return redirect(url_for("main.screen", name="AdminSupplier", a=f.get("a"), tab="stmt"))
    return redirect(url_for("main.screen", name=f.get("back") or "Admin"))


# helpers from other sections (imported last so sections can use each other)
from .orders import _cut, _with_requests  # noqa: E402
