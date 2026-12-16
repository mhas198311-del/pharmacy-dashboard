import re
import json
import os
from flask import (current_app, Blueprint, render_template, request, redirect, url_for,
                   abort, flash, jsonify)
from flask_login import login_user, logout_user, login_required, current_user
from sqlalchemy.exc import DataError as DBError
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
        ("Admin", "الموردين"), ("AdminSupplier", "صفحة المورد"), ("AdminOrders", "الطلبيات"),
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
                "PCStaff", "PCSettings", "Staff", "StaffShifts", "StaffPay", "StaffNotes",
                "StaffRequest", "StaffSupply", "Main", "PCMarketing", "PCReports", "PCLists", "Admin", "AdminStatement", "AdminReturns",
                "AdminOrders", "AdminSupplier", "AdminCheques", "AdminStaff", "Community", "Chat", "AdminNotes", "AdminDamaged", "PCInsurance", "AdminInsurance"}
STAFF_ALLOWED = {"Community", "Chat"}
for _title, _items in GROUPS:
    if _title.startswith("تطبيق الموظف"):
        STAFF_ALLOWED |= {n for n, _lbl in _items}


@bp.route("/sw.js")
def service_worker():
    r = current_app.send_static_file("sw.js")
    r.headers["Service-Worker-Allowed"] = "/"
    r.headers["Cache-Control"] = "no-cache"
    return r


@bp.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("main.home"))
    return redirect(url_for("main.login"))


@bp.route("/home")
@login_required
def home():
    """Each user opens straight on their own interface (mohamad 10-12):
    staff -> staff app; admin -> phone screens on a phone, PC home otherwise.
    The page with all screens stays at /app."""
    if current_user.role != "admin":
        return redirect(url_for("main.screen", name="Staff"))
    phone = "Mobi" in (request.headers.get("User-Agent") or "")
    return redirect(url_for("main.screen", name="Admin" if phone else "Main"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.home"))
    error = None
    if request.method == "POST":
        phone = (request.form.get("phone") or "").strip()
        pw = request.form.get("password") or ""
        user = User.query.filter_by(phone=phone).first()
        if user and user.active is not False and user.check_password(pw):
            login_user(user, remember=True)   # stays signed in on this phone (mohamad 10-12)
            return redirect(url_for("main.home"))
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
    return render_template("launcher.html", groups=groups, meta=_META, live=LIVE_SCREENS)


@bp.route("/s/<name>")
@login_required
def screen(name):
    if name not in _META:
        abort(404)
    if current_user.role != "admin" and name not in STAFF_ALLOWED:
        abort(403)
    if name == "PrintNearExpiry":
        return redirect(url_for("main.print_near_expiry"))
    m = _META[name]
    ctx = {}
    from .staff import screen_ctx
    ctx.update(screen_ctx(name))
    if name in ("Community", "Chat"):
        from . import community
        ctx.update(community.screen_ctx(name))
    if name == "Main":
        from datetime import date, datetime, timedelta
        from . import galaxy
        from .models import Cheque, StaffRequest, TimeEntry, ItemRequest, Offer, HomeTask
        now = datetime.utcnow() + timedelta(hours=3)
        today = now.date()
        months = ["كانون الثاني", "شباط", "آذار", "نيسان", "أيار", "حزيران", "تموز", "آب",
                  "أيلول", "تشرين الأول", "تشرين الثاني", "كانون الأول"]
        days = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
        ctx["greet"] = "صباح الخير" if now.hour < 12 else "مساء الخير"
        ctx["today_txt"] = "%s %d %s %d" % (days[today.weekday()], today.day, months[today.month - 1], today.year)
        done = {(o.medicine_no, o.branch, o.expiry) for o in Offer.query.filter(Offer.status != "ended")}
        cands = galaxy.cached(galaxy.marketing_candidates)[0]
        ctx["home"] = {
            "sup": Cheque.query.filter(Cheque.status.in_(("صادر", "مسلّم")),
                                       Cheque.due_date <= today + timedelta(days=7)).count()
                   + ItemRequest.query.filter_by(urgent=True, status="open").count()
                   + _late_orders()
                   + HomeTask.query.filter_by(done=False).count(),
            "ins": _ins_late(),
            "staff": StaffRequest.query.filter_by(status="pending").count()
                     + TimeEntry.query.filter_by(status="pending").count(),
            "mkt": sum(1 for c in cands if (c["no"], c["branch"], c["exp"]) not in done)}
        ctx["tasks"] = HomeTask.query.filter_by(done=False).order_by(HomeTask.at).all()
        try:
            from . import orders as _o
            ctx["order_rem"] = _o.reminders()
        except Exception:
            ctx["order_rem"] = []
        ctx["task_names"] = dict(galaxy.agents_list()) if ctx["tasks"] else {}
    if name == "PCReports":
        from datetime import date
        from . import galaxy
        from .cheques import STATUSES
        from .models import Cheque
        a, r = request.args.get("a", ""), request.args.get("r", "stmt")
        f, t, st = request.args.get("from", ""), request.args.get("to", ""), request.args.get("s", "")
        agents = galaxy.agents_list()
        rp = {"r": r, "a": a, "f": f, "t": t, "s": st, "agents": agents, "statuses": STATUSES,
              "names": dict(agents)}
        rp["title"] = {"stmt": "كشف حساب مورد", "ret": "المرتجعات الأولية المغلقة",
                       "exp": "الأدوية المنتهية بالمستودع", "chq": "تقرير الشيكات"}.get(r, "")
        if r == "stmt" and a:
            try:
                since = date.fromisoformat(f) if f else None
            except ValueError:
                since = None
            rp["detail"] = galaxy.supplier_detail(a, since)
        elif r == "ret":
            rp["rows"] = galaxy.closed_returns(a, f, t)
        elif r == "exp":
            rp["rows"] = galaxy.expired_warehouse(a)
        elif r == "chq":
            q = Cheque.query
            if a:
                q = q.filter(Cheque.agent_no == a)
            if st:
                q = q.filter(Cheque.status == st)
            if f:
                q = q.filter(Cheque.due_date >= date.fromisoformat(f))
            if t:
                q = q.filter(Cheque.due_date <= date.fromisoformat(t))
            rp["rows"] = q.order_by(Cheque.due_date).all()
        ctx["rp"] = rp
    if name == "PCMarketing":
        from . import galaxy
        from .models import Offer
        ctx["mk_tab"] = request.args.get("tab", "cand")
        done = {(o.medicine_no, o.branch, o.expiry) for o in Offer.query.filter(Offer.status != "ended")}
        cands, ctx["alone"] = galaxy.cached(galaxy.marketing_candidates)
        ctx["cands"] = [c for c in cands if (c["no"], c["branch"], c["exp"]) not in done]
        ctx["offers"] = Offer.query.filter_by(status="on").order_by(Offer.expiry).all()
    if name == "PCLists":
        from . import matching, pricelists
        ctx["lists"] = matching.lists_summary()
        ctx["whs"] = [w.name for w in matching.warehouses()]
        from . import galaxy
        ctx["agents"] = sorted(((galaxy._no(d), galaxy._name(d)) for d in galaxy._rows("MEDICINE_AGENT")), key=lambda a: a[1])
        tw = request.args.get("tpl")
        if tw:
            from .models import PriceList
            pl = PriceList.query.filter_by(wh=tw).filter(PriceList.raw.isnot(None)).order_by(PriceList.at.desc()).first()
            ctx["tpl_wh"], ctx["tpl_lines"] = tw, (pricelists.sample_lines(pl.raw) if pl else [])
            import json
            from .models import Warehouse
            w = db.session.get(Warehouse, tw)
            ctx["tpl_roles"] = {v: k for k, v in json.loads(w.tpl).items()} if w and w.tpl else {}
    if name == "PCMatching":
        from . import galaxy, matching
        offers, sugg = matching.offers_and_suggestions(galaxy.cached(galaxy.shortages))
        ctx["sugg"] = sugg
        ctx["linked_today"] = MatchLink.query.filter(
            MatchLink.at >= __import__("datetime").datetime.utcnow().replace(hour=0, minute=0)).count()
    if name == "PCOrders":
        from datetime import date, timedelta
        from . import galaxy
        from . import matching
        ctx["short"] = _with_requests(galaxy.cached(galaxy.shortages))
        ctx["short_count"] = sum(len(g["rows"]) for g in ctx["short"])
        ctx["cut_all"] = sorted(_cut().values(), key=lambda c: (c.agent_name or "", c.name or ""))
        ctx["offers"], sugg = matching.offers_and_suggestions(ctx["short"])
        ctx["need_match"] = {s["no"] for s in sugg}
        ctx["why"] = matching.reasons([x["no"] for g in ctx["short"] for x in g["rows"]], ctx["offers"], ctx["need_match"])
        bw = request.args.get("bundle")
        if bw:      # urgent item just ordered from bw: what else that warehouse has
            items = []
            for g in ctx["short"]:
                for x in g["rows"]:
                    o = ctx["offers"].get(x["no"]) or []
                    mine = next((r for r in o if r.wh == bw), None)
                    if mine and x["no"] != request.args.get("src"):
                        best = o[0].unit or 0
                        items.append({"x": x, "row": mine, "best": o[0], "on": mine is o[0] or (best and (mine.unit or 9e9) <= best * 1.05)})
            ctx["bundle"] = {"wh": bw, "items": items}
        from datetime import datetime
        from .models import OrderLine, ItemRequest, Setting, User as U
        ctx["po_tab"] = request.args.get("tab", "short")
        drafts = OrderLine.query.filter_by(status="draft").order_by(OrderLine.wh, OrderLine.name).all()
        groups = {}
        for l in drafts:
            l.wa = "%s × %d%s" % (l.wh_name or l.name, l.qty, (" (+%s)" % l.bonus) if l.bonus else "")
            groups.setdefault(l.wh, []).append(l)
        ctx["drafts"], ctx["drafts_count"] = sorted(groups.items()), len(drafts)
        ctx["ordered"] = {l.medicine_no for l in drafts}
        from . import orders as _ord
        ctx["arrivals"] = _ord.sent_orders()
        ctx["late_orders"] = sum(1 for g in ctx["arrivals"] if g["late"])
        ctx["draft_info"] = {d["wh"]: d for d in _ord.drafts()}
        ctx["agent_bonus"] = {(ag, no): d for ag, m in galaxy.cached(_agent_bonus).items() for no, d in m.items()} if ctx["po_tab"] == "short" else {}
        ctx["reps"] = {k[4:]: v for k, v in db.session.query(Setting.key, Setting.value).filter(Setting.key.like("rep:%"))}
        ctx["transfer"] = _supply()
        from .models import SupplyMark
        ctx["supply_changes"] = [m for m in SupplyMark.query.filter(
            SupplyMark.day >= date.today() - timedelta(days=7)).order_by(SupplyMark.at.desc())
            if m.state == "deleted" or m.qty != m.plan]
        ctx["transfer_count"] = len(ctx["transfer"]["send"])
        ctx["new_items"] = ItemRequest.query.filter(ItemRequest.medicine_no.is_(None), ItemRequest.status == "open").all()
        ctx["staff_names"] = {u.id: u.name for u in U.query.all()}
        t = galaxy.target_date()
        ctx["target"] = "%d/%d" % (t.day, t.month)
        last = SyncLog.query.order_by(SyncLog.at.desc()).first()
        ctx["last_sync"] = (last.at + timedelta(hours=3)).strftime("%H:%M") if last else "—"
    if name == "PCCheques":
        from . import galaxy, cheques as chq
        from .models import Cheque
        allc = Cheque.query.order_by(Cheque.number.desc()).all()
        st = request.args.get("status", "")
        ctx["sup_names"] = {s["no"]: s["name"] for s in galaxy.suppliers()}
        ctx["cheques"] = [c for c in allc if not st or c.status == st]
        ctx["status"], ctx["statuses"] = st, chq.STATUSES
        ctx["seq_note"], ctx["seq_ok"] = chq.sequence_note(allc)
        ctx["bank"] = chq.bank_balance()
        ctx["days"], ctx["short_from"] = chq.day_by_day(allc, ctx["bank"])
        import json
        from .models import Obligation, Draft
        ctx["v"] = request.args.get("v", "")
        ctx["obs"] = Obligation.query.order_by(Obligation.deferred, Obligation.day, Obligation.name).all()
        dr = db.session.get(Draft, "cheques") if ctx["v"] == "import" else None
        ctx["imp"] = json.loads(dr.data) if dr else None
        if ctx["imp"]:
            ctx["agents"] = galaxy.agents_list()
            ctx["sup_names"].update(dict(ctx["agents"]))
            cnt = {}
            for c in ctx["imp"]["cheques"]:
                k = cnt.setdefault(c["name"], [0, 0.0, 0])
                k[0] += 1
                if c["status"] != "مصروف":
                    k[1] += c["amount"]
                    k[2] += 1
            ctx["imp_cnt"] = cnt
    if name in ("PCInsurance", "AdminInsurance"):
        from . import insurance as ins
        c, b = request.args.get("c", ""), request.args.get("b", "")
        bens = ins.beneficiaries()
        counts = {}
        for f in ins.forms():       # one pass, reused by every summary below
            counts[f["comp"]] = counts.get(f["comp"], 0) + 1
        comps = ins.companies()
        ctx["counts"] = counts
        ctx["comps"] = sorted(((k, v) for k, v in comps.items() if counts.get(k)), key=lambda x: -counts[x[0]])
        ctx["bens"] = sorted(((k, v["name"]) for k, v in bens.items() if v["comp"] == c), key=lambda x: x[1]) if c else []
        ctx["c"], ctx["b"], ctx["itab"] = c, b, request.args.get("tab", "comp")
        ctx["dopen"] = request.args.get("d", "")
        ctx["s"] = ins.summary(c, b or None) if c else None
        objs = [f for m in (ctx["s"] or {}).get("months", []) for f in m["rows"] if f["state"] == "objection"]
        ctx["objn"], ctx["objsum"] = len(objs), sum(f["remaining"] for f in objs)
        bname = dict(ctx["bens"]).get(b, "")
        ctx["objp"] = {"to": "السادة " + comps.get(c, "") + " المحترمين" + ("، المستفيد: " + bname if bname else ""),
                       "title": "الموضوع: اعتراض على خصومات مطالبات",
                       "sub": "%d نموذج · مجموع الفروقات %.2f دينار" % (ctx["objn"], ctx["objsum"]),
                       "letter": "تحية طيبة وبعد،\nنرجو التكرم بمراجعة النماذج المبينة أدناه، حيث تم تسديدها بأقل من "
                                 "المبلغ المستحق، وتسديد الفروقات الظاهرة في الجدول، أو تزويدنا بأسباب الخصم.",
                       "after": "وتفضلوا بقبول فائق الاحترام والتقدير،", "sign": "صيدلية H2O - الإدارة"}
        if name == "AdminInsurance":
            ctx["all"] = [(k, comps[k], ins.summary(k, b or None) if k == c else ins.summary(k)) for k, _n in ctx["comps"][:12]]
            from .models import InsPayment, InsAlloc
            ctx["cbens"] = {}    # only beneficiaries with open forms on the screen
            for k, _n in ctx["comps"][:12]:
                seen = {f["benif"]: f["benif_name"] for f in ins.forms(k)
                        if f["remaining"] > 0.005 and f["state"] != "skip"}
                ctx["cbens"][k] = sorted(seen.items(), key=lambda x: x[1])
            ctx["pays"] = {k: InsPayment.query.filter_by(comp=k).order_by(InsPayment.day.desc()).limit(30).all()
                           for k, _n in ctx["comps"][:12]}
            ctx["used"] = dict(db.session.query(InsAlloc.payment_id, db.func.sum(InsAlloc.amount))
                               .group_by(InsAlloc.payment_id).all())
            ctx["today"] = __import__("datetime").date.today().isoformat()
            ctx["ptab"] = request.args.get("t", "claims")
    if name.startswith("Admin"):
        ctx.update(_admin_ctx(name))
    if name == "PCFiling":
        from . import galaxy, filing, cheques as chq
        from .models import Cheque, FiledDoc
        ctx["done"] = request.args.get("f") == "done"
        ctx["files"] = filing.papers(done=ctx["done"])
        pend = ctx["files"] if not ctx["done"] else filing.papers(done=False)
        ctx["pending_count"] = sum(g["count"] for g in pend)
        ctx["sup_names"] = {s["no"]: s["name"] for s in galaxy.suppliers()}
        allc = Cheque.query.all()
        ctx["open_cheques"] = [{"id": c.id, "agent": c.agent_no, "number": c.number,
                                "amount": c.amount, "due": c.due_date.strftime("%d/%m")}
                               for c in allc if c.status == "صادر"]
        ctx["seq_note"], ctx["seq_ok"] = chq.sequence_note(allc)
        ctx["filing_start"] = filing.start_date()
    if name == "PCSuppliers":
        from . import galaxy
        ctx["sups"] = galaxy.suppliers()
        pick = request.args.get("agent") or (ctx["sups"][0]["no"] if ctx["sups"] else "")
        ctx["sup"] = galaxy.supplier_detail(pick) if pick else None
        from .models import Cheque
        ctx["open_cheques"] = Cheque.query.filter(Cheque.agent_no == pick,
                                                  Cheque.status.in_(("صادر", "مسلّم"))).count() if pick else 0
        ctx["tab"] = request.args.get("tab", "statement")
        if ctx["sup"] and ctx["tab"] in ("stock", "expiring"):
            ctx["wh"], ctx["exp"] = galaxy.cached(galaxy.supplier_stock, pick)
        elif ctx["sup"] and ctx["tab"] == "notes":
            from .models import SupplierNote
            ctx["notes"] = SupplierNote.query.filter_by(agent_no=pick).order_by(SupplierNote.at.desc()).limit(200).all()
        elif ctx["sup"] and ctx["tab"] == "returns":
            ctx["rets"] = galaxy.cached(galaxy.pending_returns, pick)
        elif ctx["sup"] and ctx["tab"] == "short":
            ctx["short"] = next((g for g in galaxy.cached(galaxy.shortages) if g["agent"] == pick), None)
    return render_template("viewer.html", name=name, meta=m,
                           template="screens/%s.html" % name, **ctx)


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
    if isinstance(rows, dict):          # PowerShell sends a lone row as an object
        rows = [rows]
    if not key_cols:
        abort(400)
    recs = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        rk = "|".join(str(row.get(k, "")) for k in key_cols)[:160]
        recs[rk] = {"source_table": table, "row_key": rk, "data": row}
    now = db.session.query(db.func.now()).scalar()
    if recs:
        vals = [dict(r, synced_at=now) for r in recs.values()]
        if db.engine.dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
            st = insert(GalaxyRow.__table__).values(vals)
            db.session.execute(st.on_conflict_do_update(
                index_elements=["source_table", "row_key"],
                set_={"data": st.excluded.data, "synced_at": st.excluded.synced_at}))
        else:
            for v in vals:
                db.session.merge(GalaxyRow(**v))
    db.session.commit()
    return {"ok": True, "table": table, "rows": len(recs), "at": now.isoformat()}, 200


@bp.route("/ingest/<table>/finish", methods=["POST"])
def ingest_finish(table):
    """End of one table's run: drop rows that no longer exist in the pharmacy
    program (e.g. a sold-out batch) and write ONE log line with rows + duration.
    Safety: if this run saw under half of the previous run, keep the old rows.
    (Compared with the previous run, not with what we hold: some Galaxy tables
    get rebuilt, so their row ids change every run and old copies must go.)"""
    if not INGEST_TOKEN or request.headers.get("X-Sync-Token") != INGEST_TOKEN:
        abort(401)
    from datetime import datetime
    p = request.get_json(force=True, silent=True) or {}
    seen = int(p.get("rows") or 0)
    note = str(p.get("note") or "")[:200]
    q = GalaxyRow.query.filter(GalaxyRow.source_table == table)
    prev = SyncLog.query.filter_by(source_table=table).order_by(SyncLog.at.desc()).first()
    base = prev.rows if prev and prev.rows else q.count()
    pruned = 0
    since = p.get("since")
    if since and seen and seen * 2 >= base:
        cut = datetime.fromisoformat(since)
        pruned = q.filter(GalaxyRow.synced_at < cut).delete(synchronize_session=False)
    elif since and seen:
        note = (note + " · ما انحذف شي (قراءة ناقصة؟)").strip(" ·")
    if pruned:
        note = (note + " · انحذف %d" % pruned).strip(" ·")
    db.session.add(SyncLog(source_table=table, rows=seen, note=note))
    db.session.commit()
    return {"ok": True, "table": table, "pruned": pruned}, 200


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


@bp.route("/print/near-expiry")
@login_required
def print_near_expiry():
    """Monthly A4 near-expiry sheet per pharmacy (English, LTR)."""
    if current_user.role != "admin":
        abort(403)
    from datetime import date
    from . import galaxy
    branch = request.args.get("branch", "H2O")
    if branch not in galaxy.BRANCH_CC:
        branch = "H2O"
    kind = "other" if request.args.get("kind") == "other" else "drug"
    groups = galaxy.near_expiry(branch, kind=kind)
    count = sum(len(n["rows"]) for g in groups for n in g["names"])
    return render_template("print_near_expiry.html", branch=branch, groups=groups, kind=kind,
                           count=count, today=date.today().strftime("%d/%m/%Y"))


NOTE_KINDS = ["فرق سعر", "بونص", "انتهاء", "كمية", "تأخير", "المندوب", "غير"]


def note_kinds():
    """Supplier note titles, edited by the admin in PC settings (mohamad 13-12)."""
    from .models import Setting
    s = db.session.get(Setting, "note_kinds")
    return [k for k in s.value.split("|") if k] if s and s.value else list(NOTE_KINDS)


@bp.route("/settings/note-kinds", methods=["POST"])
@login_required
def settings_note_kinds():
    if current_user.role != "admin":
        abort(403)
    from .models import Setting, SupplierNote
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
    from . import orders
    return render_template("deals.html", rows=orders.deals(item)[:60])


@bp.route("/returns/send", methods=["POST"])
@login_required
def returns_send():
    """Send a preliminary return's details to the supplier's rep (number asked once, then kept)."""
    if current_user.role != "admin":
        abort(403)
    from . import msgs
    from .models import Setting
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


@bp.route("/settings/msgs", methods=["POST"])
@login_required
def settings_msgs():
    if current_user.role != "admin":
        abort(403)
    from . import msgs
    from .models import Setting
    f = request.form
    k = f.get("key")
    if k in msgs.TEXTS:
        st = db.session.get(Setting, "msg:" + k)
        if f.get("reset") or not (f.get("text") or "").strip():
            if st:
                db.session.delete(st)
        else:
            db.session.merge(Setting(key="msg:" + k, value=f["text"].replace("\r\n", "\n")[:2000]))
        db.session.commit()
        flash("انحفظ ✓")
    return redirect(url_for("main.screen", name="PCSettings", sec="msgs"))


@bp.route("/cheques/print", methods=["GET", "POST"])
@login_required
def cheque_print():
    """Print one cheque on the bank's paper. From the cheques list (id) or a
    supplier page (agent: amount = due to pay). Everything editable first."""
    if current_user.role != "admin":
        abort(403)
    from datetime import date
    from . import cheques, galaxy
    from .models import Cheque, Setting
    if request.method == "POST":                      # save the printer shift (mm)
        st = db.session.get(Setting, "chq_offset") or Setting(key="chq_offset")
        st.value = "%s,%s" % (float(request.form.get("x") or 0), float(request.form.get("y") or 0))
        db.session.add(st)
        db.session.commit()
        return ("", 204)
    a = request.args
    c = db.session.get(Cheque, int(a["id"])) if a.get("id", "").isdigit() else None
    agent = c.agent_no if c else a.get("agent", "")
    names = dict(galaxy.agents_list())
    v = {"payee": a.get("payee") or (c.payee if c and c.payee else names.get(agent, "")),
         "amount": a.get("amount") or (("%.3f" % c.amount).rstrip("0").rstrip(".") if c else ""),
         "date": a.get("date") or (c.due_date.isoformat() if c else date.today().isoformat()),
         "number": a.get("number") or (c.number if c else "")}
    if not c and not a.get("amount") and agent:
        sup = galaxy.supplier_detail(agent)
        if sup and sup.get("due"):
            v["amount"] = "%.2f" % sup["due"]
    try:
        amt = float(v["amount"].replace(",", ""))
    except ValueError:
        amt = 0
    jd, fils = divmod(int(round(amt * 1000)), 1000)
    return render_template("print_cheque.html", c=c, agent=agent, v=v, amt=amt, jd=jd, fils=fils,
                           words=cheques.words(amt) if amt else "", F=cheques.FIELDS, paper=cheques.PAPER,
                           off=cheques.print_offset(), test=a.get("test") == "1")


@bp.route("/cheques/save", methods=["POST"])
@login_required
def cheque_save():
    """Add a cheque, or change one's amount / status. Also saves the bank balance."""
    if current_user.role != "admin":
        abort(403)
    from datetime import date
    from .models import Cheque, Setting
    f = request.form
    back = redirect(url_for("main.screen", name="AdminCheques") if f.get("mobile")
                    else url_for("main.screen", name="PCCheques", status=f.get("back", "")))
    try:
        if "bank" in f:
            st = db.session.get(Setting, "bank_balance") or Setting(key="bank_balance")
            st.value = str(float(f["bank"].replace(",", "")))
            db.session.add(st)
        elif f.get("id"):
            c = db.session.get(Cheque, int(f["id"])) or abort(404)
            if f.get("amount"):
                c.amount = float(f["amount"].replace(",", ""))
            if f.get("status"):
                c.status = f["status"]
            if f.get("post") == "ask":          # ask the company; the cheque keeps its date
                c.ask_date = date.fromisoformat(f.get("to", ""))
                db.session.commit()
                return redirect(_postpone_wa(c))
            if f.get("post") == "yes" and c.ask_date:
                c.old_due, c.due_date, c.ask_date = c.old_due or c.due_date, c.ask_date, None
            if f.get("post") == "no":
                c.ask_date = None
        else:
            num = f.get("number", "").strip()
            if not num or not f.get("agent_no"):
                raise ValueError
            db.session.add(Cheque(number=num, agent_no=re.search(r"(\d+)\s*$", f["agent_no"]).group(1),
                                  amount=float(f.get("amount", "").replace(",", "")),
                                  due_date=date.fromisoformat(f.get("due", "")),
                                  kind=f.get("kind") or "مطبوع", by=current_user.name))
        db.session.commit()
    except (ValueError, AttributeError):
        db.session.rollback()
        flash("في خانة ناقصة أو غلط")
    return back


@bp.route("/cheques/import", methods=["POST"])
@login_required
def cheque_import():
    """mohamad's cheques Excel: read -> review on the cheques screen -> save on confirm."""
    if current_user.role != "admin":
        abort(403)
    import json
    from . import cheques as chq, galaxy
    from .models import Draft
    f = request.form
    dr = db.session.get(Draft, "cheques")
    if f.get("act") == "cancel":
        if dr:
            db.session.delete(dr)
            db.session.commit()
    elif f.get("act") == "confirm" and dr:
        d = json.loads(dr.data)
        names = {nm: f.get("n%d" % i, "").strip() for i, nm in enumerate(d["names"])}
        n = chq.apply_import(d, names, {i for i in range(len(d["obligations"])) if f.get("ob%d" % i)},
                             {i for i in range(len(d["deferred"])) if f.get("df%d" % i)}, bool(f.get("paid")),
                             current_user.name)
        db.session.delete(dr)
        db.session.commit()
        flash("انضافوا %d شيك ✓" % n)
    else:
        up = request.files.get("file")
        try:
            d = chq.read_cheques_excel(up.read())
        except Exception:
            d = None
        if not d or not d["cheques"]:
            flash("ما قدرت أقرأ الملف")
        else:
            agents = galaxy.agents_list()
            d["names"] = sorted({c["name"] for c in d["cheques"]})
            used = {}
            for r in galaxy._rows("PURCHASE_INVOICE"):
                if str(r.get("INVOICE_DATE") or "") >= "2025-06":
                    used[galaxy._no(r)] = used.get(galaxy._no(r), 0) + 1
            d["suggest"] = {nm: chq.suggest_agent(nm, agents, used) for nm in d["names"]}
            d["names"].sort(key=lambda nm: (bool(d["suggest"][nm]), nm))     # the unsure ones first
            db.session.merge(Draft(key="cheques", data=json.dumps(d, ensure_ascii=False)))
            db.session.commit()
            return redirect(url_for("main.screen", name="PCCheques", v="import"))
    return redirect(url_for("main.screen", name="PCCheques"))


@bp.route("/cheques/obligation", methods=["POST"])
@login_required
def cheque_obligation():
    """Add / delete a monthly obligation, or a deferred one (owed, not now)."""
    if current_user.role != "admin":
        abort(403)
    from datetime import date
    from .models import Obligation
    f = request.form
    try:
        if f.get("del"):
            Obligation.query.filter_by(id=int(f["del"])).delete()
        else:
            db.session.add(Obligation(name=f["name"].strip(), amount=float(f["amount"].replace(",", "")),
                                      day=int(f.get("day") or 1), deferred=bool(f.get("deferred")),
                                      until=date.fromisoformat(f["until"]) if f.get("until") else None,
                                      note=f.get("note", "")[:200]))
        db.session.commit()
    except (ValueError, KeyError):
        db.session.rollback()
        flash("في خانة ناقصة أو غلط")
    return redirect(url_for("main.screen", name="PCCheques", v="ob"))


@bp.route("/filing/save", methods=["POST"])
@login_required
def filing_save():
    """Mark a paper filed / unfiled, add a receipt, or set supplier pages."""
    if current_user.role != "admin":
        abort(403)
    from datetime import date
    from . import filing
    from .models import FiledDoc, Receipt, Cheque, SupplierPage
    f = request.form
    back = redirect(url_for("main.screen", name="PCFiling", f=f.get("back", "")))
    try:
        act = f.get("act")
        if act == "file":
            db.session.merge(FiledDoc(kind=f["kind"], key=f["key"], by=current_user.name))
        elif act == "unfile":
            FiledDoc.query.filter_by(kind=f["kind"], key=f["key"]).delete()
        elif act == "page":
            if f.get("page", "").strip():
                if len(f["page"].strip()) > 20:
                    raise ValueError
                db.session.merge(SupplierPage(agent_no=f["agent_no"], page=f["page"].strip()))
        elif act == "auto":
            n, left = filing.auto_number(int(f["files"]), int(f["per"]))
            flash("انرقّم %d مورد%s" % (n, (" · %d ما إلهم مكان، زيد عدد الملفات أو الصفحات" % left) if left else ""))
            return redirect(url_for("main.screen", name="PCSettings", sec="fil"))
        elif act == "pages":
            saved, missing = filing.set_pages(f.get("text", ""))
            flash("انحفظ %d%s" % (saved, (" · ما لقيت: " + "، ".join(missing[:5])) if missing else ""))
        elif act == "receipt":
            import re as _re
            m = _re.search(r"(\d+)\s*$", f.get("agent_no", ""))
            no = m.group(1) if m else ""
            pay = f.get("pay", "cash")
            amount = f.get("amount", "").replace(",", "")
            day = date.fromisoformat(f.get("date") or date.today().isoformat())
            if not no:
                raise ValueError
            cid, method = None, "نقدي"
            if pay == "manual":
                c = Cheque(number=f["cheque_no"].strip(), agent_no=no, amount=float(amount),
                           due_date=date.fromisoformat(f["cheque_due"]), kind="يدوي",
                           status="مسلّم", by=current_user.name)
                db.session.add(c); db.session.flush()
                cid, method = c.id, "شيك " + c.number
            elif pay.isdigit():
                c = db.session.get(Cheque, int(pay)) or abort(404)
                c.status = "مسلّم"
                cid, method = c.id, "شيك " + c.number
                amount = amount or str(c.amount)
            db.session.add(Receipt(agent_no=no, number=f.get("number", "").strip(), date=day,
                                   amount=float(amount), method=method, cheque_id=cid,
                                   by=current_user.name))
        db.session.commit()
    except (ValueError, KeyError, DBError):   # a too-long value used to crash the page (9-12)
        db.session.rollback()
        flash("في خانة ناقصة أو غلط")
    return back


@bp.route("/api/suppliers")
@login_required
def api_suppliers():
    if current_user.role != "admin":
        abort(403)
    from . import galaxy
    return {"suppliers": galaxy.suppliers()}


@bp.route("/offers/save", methods=["POST"])
@login_required
def offers_save():
    """Approve ticked near-expiry candidates as offers, skip one, or end an offer."""
    if current_user.role != "admin":
        abort(403)
    from datetime import date
    from .models import Offer
    from . import galaxy
    f = request.form
    if f.get("end"):
        o = db.session.get(Offer, int(f["end"]))
        if o:
            o.status = "ended"
            o.ended_at = date.today()
        db.session.commit()
        return redirect(url_for("main.screen", name="PCMarketing", tab="on"))
    keys = [f["skip"]] if f.get("skip") else (f.getlist("pick") if f.get("approve") else [])
    if keys:
        cands = {(c["no"], c["branch"], c["exp"]): c for c in galaxy.cached(galaxy.marketing_candidates)[0]}
        for k in keys:
            c = cands.get(tuple(k.split("|")))
            if not c:
                continue
            db.session.add(Offer(medicine_no=c["no"], name=c["name"], branch=c["branch"], expiry=c["exp"],
                                 qty=c["qty"], pct=int(f.get("pct|" + k) or 25),
                                 status="skip" if f.get("skip") else "on"))
        db.session.commit()
        flash("انحفظ ✓ (%d)" % len(keys))
    return redirect(url_for("main.screen", name="PCMarketing"))


@bp.route("/lists/upload", methods=["POST"])
@login_required
def lists_upload():
    if current_user.role != "admin":
        abort(403)
    from . import matching
    done = []
    for f in request.files.getlist("files"):
        if not f.filename:
            continue
        try:
            wh, n = matching.save_list(f.read(), f.filename, request.form.get("wh") or None, current_user.name)
            done.append("%s: %d صنف" % (wh, n))
        except matching.NeedTemplate as e:
            flash("%s: حدد الأعمدة لهالمستودع (شكل الملف جديد أو تغيّر)" % e)
            return redirect(url_for("main.screen", name="PCLists", tpl=str(e)))
        except Exception as e:   # bad/unknown file: tell him, keep the others
            db.session.rollback()
            done.append("%s: %s" % (f.filename, e))
    flash(" · ".join(done) or "ما اخترت ملف")
    return redirect(url_for("main.screen", name="PCLists"))


@bp.route("/lists/wh", methods=["POST"])
@login_required
def lists_wh():
    """Add a warehouse, switch it on/off, or link it to its supplier in the program."""
    if current_user.role != "admin":
        abort(403)
    from . import matching
    from .models import Warehouse
    f = request.form
    name = (f.get("name") or "").strip()[:40]
    if not name:
        return redirect(url_for("main.screen", name="PCLists"))
    matching.warehouses(active_only=False)
    w = db.session.get(Warehouse, name) or Warehouse(name=name, active=True)
    if "active" in f:
        w.active = f["active"] == "1"
    if "agent_no" in f:
        w.agent_no = f["agent_no"] or None
    db.session.add(w)
    db.session.commit()
    matching._CACHE.clear()
    return redirect(url_for("main.screen", name="PCLists"))


@bp.route("/lists/template", methods=["POST"])
@login_required
def lists_template():
    """Save a warehouse's column template and re-read its last uploaded file."""
    if current_user.role != "admin":
        abort(403)
    import json
    from . import matching
    from .models import Warehouse, PriceList
    f = request.form
    wh = f.get("wh", "")
    tpl = {}
    for i in range(30):
        role = f.get("c%d" % i)
        if role in ("code", "name", "exp", "price", "bonus", "disc"):
            tpl[role] = i
    if "name" not in tpl or "price" not in tpl:
        flash("لازم تحدد عمود الاسم وعمود السعر عالأقل")
        return redirect(url_for("main.screen", name="PCLists", tpl=wh))
    w = db.session.get(Warehouse, wh) or abort(404)
    w.tpl = json.dumps(tpl)
    db.session.commit()
    pl = PriceList.query.filter_by(wh=wh).filter(PriceList.raw.isnot(None)).order_by(PriceList.at.desc()).first()
    if pl:
        try:
            _wh, n = matching.save_list(None, pl.filename or wh, wh, current_user.name, raw=pl.raw)
            flash("%s: انقرا %d صنف ✓" % (wh, n))
        except Exception as e:
            db.session.rollback()
            flash("%s: لسا ما انقرا، جرّب تعيين ثاني (%s)" % (wh, e))
            return redirect(url_for("main.screen", name="PCLists", tpl=wh))
    return redirect(url_for("main.screen", name="PCLists"))


@bp.route("/match/decide", methods=["POST"])
@login_required
def match_decide():
    """صح = link the warehouse row to our item; غلط = never suggest that row again."""
    if current_user.role != "admin":
        abort(403)
    from .models import PriceRow
    r = db.session.get(PriceRow, int(request.form["row"])) or abort(404)
    ok = request.form.get("ok") == "1"
    link = MatchLink.query.filter_by(supplier=r.wh, raw_name=r.name).first() or MatchLink(supplier=r.wh, raw_name=r.name)
    link.code, link.medicine_no = r.code, request.form.get("no")
    link.status, link.by = ("linked" if ok else "rejected"), current_user.name
    db.session.add(link)
    db.session.commit()
    if request.form.get("back") == "orders":
        flash("انربط ✓")
        return _orders_back("short")
    return redirect(url_for("main.screen", name="PCMatching"))


@bp.route("/insurance/save", methods=["POST"])
@login_required
def ins_save():
    if current_user.role != "admin":
        abort(403)
    from datetime import date
    from . import insurance as ins
    f = request.form
    c = f.get("c", "")
    if f.get("act") == "pay":
        try:
            left = ins.add_payment(c, float(f["amount"].replace(",", "")), date.fromisoformat(f["day"]),
                                   f.get("note", ""), current_user.name, allocate=False)
            flash("انحفظت ✓ · بتستنى تفاصيلها على الكمبيوتر" if f.get("back") == "AdminInsurance"
                  else "انحفظت ✓ · ارفع ملف تفاصيلها")
        except (ValueError, KeyError):
            flash("تأكد من القيمة والتاريخ")
        if f.get("back") == "AdminInsurance":
            return redirect(url_for("main.screen", name="AdminInsurance", c=c, t="pays"))
        return redirect(url_for("main.screen", name="PCInsurance", tab="pay", c=c))
    if f.get("act") in ("detail", "confirm", "cancel"):   # company detail file: propose, review, confirm
        pid = int(f["id"])
        if ins.paid_full(pid):
            flash("الدفعة انطابقت، ما بتنعدل")
        elif f["act"] == "cancel":
            ins.cancel_detail(pid)
        elif f["act"] == "confirm":
            picks = {int(k[1:]): (f.get("m%s" % k[1:]) or "").strip() or v for k, v in f.items() if k[0] == "p" and k[1:].isdigit()}
            r = ins.confirm_detail(pid, picks)
            if r:
                flash("انطابق %d نموذج بـ %.3f" % (r["matched"], r["matched_net"]) +
                      (" · %d سطر بدون نموذج" % len(r["missing"]) if r["missing"] else " ✓"))
        else:
            up = request.files.get("file")
            try:
                ok = up and up.filename and ins.propose_detail(pid, up.filename, up.read())
            except Exception:                  # an unknown layout must not break the screen
                db.session.rollback()
                ok = None
            flash("راجع المطابقة وأكّد" if ok else "ما قدرت أقرأ الملف")
        return redirect(url_for("main.screen", name="PCInsurance", tab="pay", c=c, d=pid))
    if f.get("act") == "editpay":      # only a payment not matched yet (nothing put against forms)
        from .models import InsPayment, InsAlloc
        p = db.session.get(InsPayment, int(f["id"]))
        if p and not ins.paid_full(p.id):
            try:
                p.amount, p.day = float(f["amount"].replace(",", "")), date.fromisoformat(f["day"])
                db.session.commit()
                flash("انعدلت ✓")
            except (ValueError, KeyError):
                flash("تأكد من القيمة والتاريخ")
        return redirect(url_for("main.screen", name="AdminInsurance", c=c, t="pays"))
    if f.get("act") == "delpay":
        from .models import InsAlloc
        if ins.paid_full(int(f["id"])):   # matched: locked (mohamad 12-12)
            flash("الدفعة انطابقت، ما بتنحذف")
        else:
            ins.delete_payment(int(f["id"]))
        if f.get("back") == "AdminInsurance":
            return redirect(url_for("main.screen", name="AdminInsurance", c=c, t="pays"))
        return redirect(url_for("main.screen", name="PCInsurance", tab="pay", c=c))
    ins.set_state(f["form"], f.get("state", ""), current_user.name)
    return redirect(url_for("main.screen", name="PCInsurance", c=c, m=f.get("m", "")))


@bp.route("/supplier/note", methods=["POST"])
@login_required
def supplier_note():
    """Staff or admin note about a supplier / its rep."""
    from .models import SupplierNote
    f = request.form
    from . import attach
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
    from . import galaxy
    from .models import SupplierNote, Topic, ChatSession, ChatMessage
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


def _ins_late():
    from . import insurance
    return insurance.late_count()


def _drafts():
    from .models import OrderLine, Setting
    groups = {}
    drafts = OrderLine.query.filter_by(status="draft").order_by(OrderLine.wh, OrderLine.name).all()
    for l in drafts:
        l.wa = "%s × %d%s" % (l.wh_name or l.name, l.qty, (" (+%s)" % l.bonus) if l.bonus else "")
        groups.setdefault(l.wh, []).append(l)
    reps = {k[4:]: v for k, v in db.session.query(Setting.key, Setting.value).filter(Setting.key.like("rep:%"))}
    return sorted(groups.items()), len(drafts), reps


def _agent_bonus():
    """{agent: {item: last AGENT_BONUS row}} (built once per sync)."""
    from . import galaxy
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
    from . import galaxy
    ctx = {}
    a = request.args.get("a", "")
    if name == "Admin":
        short = _with_requests(galaxy.cached(galaxy.shortages))
        n = {g["agent"]: len(g["rows"]) for g in short}
        sups = galaxy.suppliers()
        for x in sups:
            x["short"] = n.get(x["no"], 0)
        from .models import SupplierNote
        oth = dict(galaxy.cached(galaxy.other_counts))
        for (ag, k) in db.session.query(SupplierNote.agent_no, db.func.count()).filter(
                db.or_(SupplierNote.done.is_(None), SupplierNote.done.is_(False)),
                db.or_(SupplierNote.by_id.is_(None), SupplierNote.by_id != current_user.id)).group_by(SupplierNote.agent_no):
            oth[ag] = oth.get(ag, 0) + k
        for x in sups:
            x["other"] = oth.get(x["no"], 0)
        ctx["sups"] = sorted(sups, key=lambda x: (-x["short"], -x["other"], x["name"]))
        ctx["urgent"] = [dict(x, agent=g["agent"], agent_name=g["name"]) for g in short for x in g["rows"] if x["urgent"]]
        from .models import ItemRequest, User as U
        ctx["new_items"] = ItemRequest.query.filter(ItemRequest.medicine_no.is_(None), ItemRequest.status == "open").order_by(ItemRequest.at).all()
        ctx["staff_names"] = {u.id: u.name for u in U.query.all()}
        ctx["drafts_count"] = _drafts()[1]
        from . import orders as _o
        ctx["order_rem"] = _o.reminders()
    elif name == "AdminSupplier":
        from . import matching, orders as _o
        from .models import SupplierNote
        tab = request.args.get("tab", "short")
        det = galaxy.supplier_detail(a) if a else None
        ctx.update(tab=tab, det=det, a=a, focus=request.args.get("focus", ""))
        if det:
            short = _with_requests(galaxy.cached(galaxy.shortages))
            g = next((g for g in short if g["agent"] == a), None)
            ctx["rows"] = g["rows"] if g else []
            ctx["cut_rows"] = [c for c in _cut().values() if c.agent_no == a]
            ctx["agent_name"] = det["name"]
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
        from .models import Setting
        ctx["reps"] = {st.key[4:]: st.value for st in Setting.query.filter(Setting.key.like("rep:%"))}
    elif name == "AdminOrders":
        from . import orders as _o
        _d, _n, ctx["reps"] = _drafts()
        ctx["drafts"], ctx["arrivals"] = _o.drafts(), _o.sent_orders()
    elif name in ("AdminNotes", "AdminDamaged"):
        from .models import SupplierNote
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
        from . import cheques as chq
        from .models import Cheque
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
        from .models import TimeEntry, StaffRequest
        from .staff import week_grid, week_start
        today = date.today()
        users = {u.id: u for u in User.query.all()}
        ctx["on_now"] = [(e, users[e.user_id]) for e in TimeEntry.query.filter_by(day=today).all()
                         if e.time_in and not e.time_out and e.user_id in users]
        ctx["grid"] = week_grid(week_start(today))
        from .models import ShiftTask, TaskDone
        done = {t.task_id for t in TaskDone.query.filter_by(day=today)}
        tasks = {}
        for t in ShiftTask.query.all():
            tasks.setdefault(t.slot, []).append(t.id in done)
        ctx["tasks_today"] = sorted((k, sum(v), len(v)) for k, v in tasks.items())
        ctx["pending_n"] = StaffRequest.query.filter_by(status="pending").count() + \
            TimeEntry.query.filter_by(status="pending").count()
    return ctx


def _orders_back(tab="orders"):
    if tab == "home":
        return redirect(url_for("main.screen", name="Main"))
    if tab == "m":
        return redirect(url_for("main.screen", name="AdminOrders"))
    return redirect(url_for("main.screen", name="PCOrders", tab=tab))


@bp.route("/orders/add", methods=["POST"])
@login_required
def order_add():
    """Put a shortage item on an order: a warehouse list row (bonus can be
    edited), or the agent directly. An urgent item opens the bundle box."""
    if current_user.role != "admin":
        abort(403)
    from .models import OrderLine, PriceRow
    f = request.form
    qty = max(1, int(f.get("qty") or 1))
    name = f.get("name") or f["no"]
    if f.get("agent"):
        db.session.add(OrderLine(medicine_no=f["no"], name=name, wh=f["agent"][:40], wh_name=name[:200],
                                 qty=qty, bonus=(f.get("bonus") or "")[:20] or None, by=current_user.name))
        wh = f["agent"]
    else:
        r = db.session.get(PriceRow, int(f["row"])) or abort(404)
        db.session.add(OrderLine(medicine_no=f["no"], name=name[:200], wh=r.wh, wh_name=r.name,
                                 qty=qty, bonus=(f.get("bonus", r.bonus) or "")[:20] or None,
                                 price=r.price, by=current_user.name))
        wh = r.wh
    from .models import ItemRequest
    ItemRequest.query.filter_by(medicine_no=f["no"], status="open", mode="pin").update({"status": "closed"})
    db.session.commit()
    flash("انضاف لطلبية %s ✓" % wh)
    if f.get("back") == "m":
        return _orders_back("m")
    if f.get("back") == "sup":
        return redirect(url_for("main.screen", name="AdminSupplier", a=f.get("a", "")))
    if f.get("urgent") and not f.get("agent"):
        return redirect(url_for("main.screen", name="PCOrders", tab="short", bundle=wh, src=f["no"]))
    return _orders_back("short")


@bp.route("/items/search")
@login_required
def items_search():
    """Search box on a supplier's list: items by name (this supplier's first)."""
    if current_user.role != "admin":
        abort(403)
    from . import galaxy
    names = dict(galaxy.agents_list())
    return jsonify([dict(x, agent_name=names.get(x["agent"], "")) for x in
                    galaxy.search_items(request.args.get("q", ""), request.args.get("a"))])


@bp.route("/orders/pin", methods=["POST"])
@login_required
def order_pin():
    """Add an item that is not on the shortage list: it joins its supplier's list
    with all its info (stock, sales, offers, bonuses) until it is ordered."""
    if current_user.role != "admin":
        abort(403)
    from .models import ItemRequest
    f = request.form
    no = (f.get("no") or "").strip()
    if no and not ItemRequest.query.filter_by(medicine_no=no, status="open").first():
        db.session.add(ItemRequest(user_id=current_user.id, branch="H2O", medicine_no=no,
                                   name_text=(f.get("name") or no)[:160], mode="pin"))
        db.session.commit()
    if f.get("back") == "sup":
        return redirect(url_for("main.screen", name="AdminSupplier", a=f.get("a", ""), focus=no) + "#it" + no)
    return redirect(url_for("main.screen", name="PCOrders", tab="short", focus=no))


@bp.route("/orders/unpin", methods=["POST"])
@login_required
def order_unpin():
    if current_user.role != "admin":
        abort(403)
    from .models import ItemRequest
    f = request.form
    ItemRequest.query.filter_by(medicine_no=f.get("no"), status="open", mode="pin").update({"status": "closed"})
    db.session.commit()
    if f.get("back") == "sup":
        return redirect(url_for("main.screen", name="AdminSupplier", a=f.get("a", "")))
    return redirect(url_for("main.screen", name="PCOrders", tab="short"))


@bp.route("/orders/add-new", methods=["POST"])
@login_required
def order_add_new():
    """A new item a staff member asked for (not in the program yet): the admin
    picks its supplier on the phone and it goes on that supplier's order."""
    if current_user.role != "admin":
        abort(403)
    import re
    from .models import ItemRequest, OrderLine
    r = db.session.get(ItemRequest, int(request.form["id"])) or abort(404)
    m = re.search(r"(\d+)\s*$", request.form.get("agent", ""))
    if not m:
        flash("اختار المورد من القائمة")
        return redirect(url_for("main.screen", name="Admin"))
    qty = max(1, int(request.form.get("qty") or r.qty or 1))
    db.session.add(OrderLine(medicine_no=None, name=(r.name_text or "")[:200], wh=m.group(1), wh_name=(r.name_text or "")[:200],
                             qty=qty, by=current_user.name))
    r.status = "ordered"
    db.session.commit()
    flash("انضاف لطلبية المورد ✓")
    return redirect(url_for("main.screen", name="Admin"))


@bp.route("/orders/add-many", methods=["POST"])
@login_required
def order_add_many():
    """Several items at once: "اعتمد المقترح للكل" or the urgent bundle box.
    Fields: pick = "<row id>|<item no>|<qty>|<name>" (checked ones only)."""
    if current_user.role != "admin":
        abort(403)
    from .models import OrderLine, PriceRow
    n = 0
    for v in request.form.getlist("pick"):
        try:
            rid, no, qty, name = v.split("|", 3)
            r = db.session.get(PriceRow, int(rid))
        except ValueError:
            continue
        if r:
            db.session.add(OrderLine(medicine_no=no, name=name[:200], wh=r.wh, wh_name=r.name,
                                     qty=max(1, int(qty or 1)), bonus=(r.bonus or "")[:20] or None,
                                     price=r.price, by=current_user.name))
            n += 1
    db.session.commit()
    flash("انضاف %d صنف للطلبيات ✓" % n)
    return _orders_back("short")


@bp.route("/api/wh-search")
@login_required
def wh_search():
    """دوّر عليه بالقوائم: warehouse list rows matching a part of the name."""
    from . import matching
    return {"rows": [{"id": r.id, "wh": r.wh, "name": r.name, "exp": r.exp or "", "unit": r.unit,
                      "bonus": r.bonus or "", "cash": r.cash} for r in matching.search_rows(request.args.get("q", ""))]}


@bp.route("/orders/remark", methods=["POST"])
@login_required
def order_remark():
    """Arrival remark: حفظ = goes to the supplier's rep notes, تخطي = dropped."""
    if current_user.role != "admin":
        abort(403)
    from .models import ArrivalCheck, SupplierNote
    f = request.form
    st = "saved" if f.get("state") == "saved" else "skipped"
    db.session.merge(ArrivalCheck(key=f["key"][:60], state=st))
    if st == "saved" and f.get("agent"):
        db.session.add(SupplierNote(agent_no=f["agent"], kind="وصول طلبية", text=f.get("text", "")[:500],
                                    by=current_user.name))
    db.session.commit()
    return _orders_back(f.get("tab", "orders"))


@bp.route("/orders/del", methods=["POST"])
@login_required
def order_del():
    if current_user.role != "admin":
        abort(403)
    from .models import OrderLine
    l = db.session.get(OrderLine, int(request.form["id"]))
    if l and l.status == "draft":
        db.session.delete(l)
        db.session.commit()
    return _orders_back(request.form.get("tab", "orders"))


@bp.route("/orders/send", methods=["POST"])
@login_required
def order_send():
    """أكّد = the draft becomes a sent order. أكّد وأرسل = also save the rep's
    number (asked once) and open WhatsApp to him with the order text."""
    if current_user.role != "admin":
        abort(403)
    from datetime import datetime
    from urllib.parse import quote
    from .models import OrderLine, Setting
    f = request.form
    wh = f["wh"]
    lines = OrderLine.query.filter_by(status="draft", wh=wh).order_by(OrderLine.name).all()
    for l in lines:
        l.status, l.sent_at = "sent", datetime.utcnow()
    phone = re.sub(r"[^\d]", "", f.get("phone", ""))
    if phone:
        db.session.merge(Setting(key="rep:" + wh, value=phone))
    db.session.commit()
    if f.get("wa") and lines:
        from . import msgs
        rep = db.session.get(Setting, "rep:" + wh)
        body = "\n".join(msgs.text("order_line", **{"الصنف": l.wh_name or l.name, "الكمية": l.qty,
                                                    "البونص": msgs.text("order_bonus", **{"البونص": l.bonus}) if l.bonus else ""})
                         for l in lines)
        return redirect(msgs.link(rep.value if rep else "", msgs.text("order", **{"المورد": wh, "الأصناف": body})))
    flash("تأكدت طلبية %s ✓" % wh)
    return _orders_back(f.get("tab", "orders"))


@bp.route("/orders/line", methods=["POST"])
@login_required
def order_line():
    """Edit (count + bonus) or delete a draft line; cancel a sent line that did
    not arrive; cancel a whole draft order. Anything cancelled goes back to the
    shortages by itself (it is no longer booked)."""
    if current_user.role != "admin":
        abort(403)
    from .models import OrderLine
    f = request.form
    act = f.get("act")
    if act == "cancel_all":
        OrderLine.query.filter_by(status="draft", wh=f["wh"]).delete()
    else:
        l = db.session.get(OrderLine, int(f["id"])) or abort(404)
        if act == "edit" and l.status == "draft":
            l.qty = max(1, int(f.get("qty") or l.qty or 1))
            l.bonus = (f.get("bonus") or "").strip()[:20] or None
        elif act == "del" and l.status == "draft":
            db.session.delete(l)
        elif act == "cancel" and l.status == "sent":
            l.status = "cancelled"
    db.session.commit()
    return _orders_back(f.get("tab", "orders"))


@bp.route("/orders/rep", methods=["POST"])
@login_required
def order_rep():
    if current_user.role != "admin":
        abort(403)
    from .models import Setting
    db.session.merge(Setting(key="rep:" + request.form["wh"], value=request.form.get("phone", "").strip()))
    db.session.commit()
    return _orders_back(request.form.get("tab", "orders"))


@bp.route("/api/stock/<no>")
@login_required
def api_stock(no):
    """Boxes on sale (places 1 + 3) per branch for one item."""
    from . import galaxy
    return galaxy.item_stock(no)


@bp.route("/supplier/<agent_no>/opening", methods=["POST"])
@login_required
def supplier_opening(agent_no):
    """Save the opening balance + its date that mohamad enters for a supplier."""
    if current_user.role != "admin":
        abort(403)
    from datetime import date
    from .models import SupplierOpening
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


@bp.route("/settings/ins", methods=["POST"])
@login_required
def settings_ins():
    """Insurance settings: service fee % and the matching method per company."""
    if current_user.role != "admin":
        abort(403)
    from .models import Setting
    f = request.form
    if "service" in f:
        try:
            v = float(f["service"])
            if not 0 <= v < 50:
                raise ValueError
            db.session.merge(Setting(key="ins_service", value=str(v)))
        except ValueError:
            flash("النسبة لازم تكون رقم بين 0 و 50")
    if f.get("comp") and f.get("match") in ("form", "member"):
        db.session.merge(Setting(key="ins_match:%s" % f["comp"][:40], value=f["match"]))
    db.session.commit()
    return redirect(url_for("main.screen", name="PCSettings", sec="ins"))


@bp.route("/supplier/terms", methods=["POST"])
@login_required
def supplier_terms():
    """Save one supplier's (or the default "*") credit / statement / order-month settings."""
    if current_user.role != "admin":
        abort(403)
    from .models import SupplierTerm, Setting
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


@bp.route("/sync-status")
@login_required
def sync_status():
    if current_user.role != "admin":
        abort(403)
    from datetime import timedelta
    logs = (SyncLog.query.order_by(SyncLog.at.desc()).limit(50).all())
    names = {"MEDICINE_CARD": "الأصناف", "MEDICINE_AGENT": "الموردين",
             "CHAIN_MED_INVENTORY": "المخزون والصلاحية",
             "MED_AGENT_COST_BALANCE": "أرصدة الموردين",
             "PURCHASE_INVOICE": "فواتير الشراء",
             "RETURN_DEBIT_VOUCHER_TIT": "مرتجعات أولية",
             "RETURN_INVOICE": "مرتجعات رسمية",
             "MEDICINE_CLASS": "تصنيفات الأصناف",
             "SCIENTIFIC_NAME_CODE": "الأسماء العلمية",
             "MEDICINE_DTL_CARD": "ربط الأصناف بالاسم العلمي",
             "PRODUCT_SPECIFICATION": "أنواع الأصناف",
             "SALES_SUMMARY": "ملخص المبيعات",
             "INSURANCE_COMP_DEFINITION": "شركات التأمين",
             "BENIFICIARY_COMP_DEFINITION": "المستفيدين",
             "INSURANCE_FORMS": "نماذج التأمين",
             "PURCHASE_LINES": "أصناف فواتير الشراء", "AGENT_BONUS": "آخر بونص من كل مورد", "DEAL_LINES": "بونص وخصم آخر سنة"}
    return render_template("sync_status.html", logs=logs, names=names,
                           tz=timedelta(hours=3))  # Amman time


def _req_tuple():
    """Open staff requests as (no, branch key, extra qty) for galaxy.supply."""
    from .models import ItemRequest
    return tuple(sorted((str(r.medicine_no), "ph" if r.branch == "Pharmacity" else "h2o",
                         (r.qty or 1) if r.mode == "custom" else 0)
                        for r in ItemRequest.query.filter(ItemRequest.medicine_no.isnot(None), ItemRequest.status == "open")))


def _supply():
    from . import galaxy
    return galaxy.without_excluded(galaxy.cached(galaxy.supply, None, _req_tuple()), requested=_requested())


def _cut():
    """N/A (مقطوع) marks still in force, {item: CutItem}. A mark ends by itself
    once the item is on a warehouse list uploaded after it (linked row) or on
    a purchase invoice dated after it."""
    from datetime import datetime, date
    from flask import g
    from . import galaxy, orders
    from .models import CutItem, MatchLink, PriceList, PriceRow
    if "_cut" in g:                              # once per request (it reads every list row)
        return g._cut
    marks = g._cut = {c.medicine_no: c for c in CutItem.query.all()}
    if not marks:
        return marks
    bought = galaxy.cached(orders.last_bought)
    newest = {}                                  # warehouse -> when its current list came
    for l in PriceList.query.filter(PriceList.at.isnot(None)):
        newest[l.wh] = max(newest.get(l.wh, l.at), l.at)
    rows = set()
    for wh, code, name in db.session.query(PriceRow.wh, PriceRow.code, PriceRow.name).filter(PriceRow.wh.in_(list(newest))):
        rows.add((wh, code)); rows.add((wh, name))
    listed = {}
    for m in MatchLink.query.filter(MatchLink.status == "linked", MatchLink.medicine_no.in_(list(marks))):
        if (m.supplier, m.code) in rows or (m.supplier, m.raw_name) in rows:
            listed[m.medicine_no] = max(listed.get(m.medicine_no, newest[m.supplier]), newest[m.supplier])
    today = date.today()
    for no, c in list(marks.items()):
        at = c.at or datetime.utcnow()
        if (c.until and today >= c.until) or bought.get(no, "") >= at.date().isoformat() or \
                (not c.until and listed.get(no) and listed[no] > at):      # postponed: new lists don't end it
            db.session.delete(c)
            del marks[no]
    db.session.commit()
    return marks


@bp.route("/cut", methods=["POST"])
@login_required
def cut_item():
    """N/A button: mark an item مقطوع, or bring it back to the shortages."""
    if current_user.role != "admin":
        abort(403)
    from .models import CutItem
    f = request.form
    c = db.session.get(CutItem, f["no"])
    if f.get("act") == "back":
        if c:
            db.session.delete(c)
        flash("رجع للنواقص ✓")
    elif f.get("act") == "later":                     # postpone to the 1st of next month (mohamad 15-12)
        from datetime import date
        t = date.today()
        until = date(t.year + (t.month == 12), t.month % 12 + 1, 1)
        if c:
            c.until = until
        else:
            db.session.add(CutItem(medicine_no=f["no"], name=(f.get("name") or "")[:200], agent_no=f.get("a") or None,
                                   agent_name=(f.get("agent") or "")[:200], by=current_user.name, until=until))
        flash("تأجّل لـ %s ✓" % until.strftime("%d/%m"))
    elif not c:
        db.session.add(CutItem(medicine_no=f["no"], name=(f.get("name") or "")[:200], agent_no=f.get("a") or None,
                               agent_name=(f.get("agent") or "")[:200], by=current_user.name))
        flash("انعلّم مقطوع (N/A) ✓")
    db.session.commit()
    if f.get("back") == "sup":
        return redirect(url_for("main.screen", name="AdminSupplier", a=f.get("a", "")))
    return _orders_back("short")


def req_state(r, cut=None, lines=None):
    """Where a staff item request stands (mohamad 15-12):
    locked = the admin put it on an order (the employee can no longer edit it);
    sent = the date the order holding it was confirmed; na = marked N/A."""
    from .models import OrderLine
    if lines is None:
        lines = OrderLine.query.filter(OrderLine.status != "cancelled").all()
    mine = [l for l in lines if (l.medicine_no == r.medicine_no if r.medicine_no else
                                 (not l.medicine_no and l.name == (r.name_text or "")[:200]))
            and (not r.at or not l.at or l.at >= r.at)]
    sent = min((l.sent_at for l in mine if l.status == "sent" and l.sent_at), default=None)
    c = (cut if cut is not None else _cut()).get(r.medicine_no) if r.medicine_no else None
    return {"locked": bool(mine) or r.status != "open", "sent": sent, "na": bool(c) and not c.until,
            "later": c.until if c and c.until else None}


def _requested():
    from .models import ItemRequest
    return {str(n) for (n,) in db.session.query(ItemRequest.medicine_no).filter(
        ItemRequest.medicine_no.isnot(None), ItemRequest.status == "open")}


def _with_requests(short):
    """Shortages + staff requests + what is already ordered (mohamad 10-12):
    - regular request: the need comes from the sales only (shown even if small);
      custom request: the asked quantity is added on top of the sales need;
    - each requester's name and branch tags the row; urgent ones first;
    - a requested item that is not short joins its supplier's group;
    - quantities on an order (draft, or sent and not arrived / not cancelled)
      are taken off the need, and the row leaves the list once fully covered."""
    from . import galaxy, orders
    from .models import ItemRequest, User
    from . import attach
    names = {u.id: u.name for u in User.query.all()}
    req = {}
    for r in ItemRequest.query.filter(ItemRequest.medicine_no.isnot(None), ItemRequest.status == "open"):
        q = req.setdefault(str(r.medicine_no), {"br": set(), "who": [], "add": 0, "urgent": False})
        q["br"].add(r.branch or "H2O")
        q["who"].append({"name": names.get(r.user_id, ""), "br": r.branch or "H2O", "urgent": bool(r.urgent),
                         "add": (r.qty or 1) if r.mode == "custom" else 0,
                         "phone": r.phone or "", "note": r.note or r.customer or "", "id": r.id, "pin": r.mode == "pin",
                         "info": bool(r.phone or r.note or r.customer or attach.of("item_req", r.id))})
        if r.mode == "custom":
            q["add"] += r.qty or 1
        q["urgent"] = q["urgent"] or bool(r.urgent)
    booked = orders.booked()
    excl = galaxy.excluded()
    if excl:     # staff exception list: that branch's need leaves the list unless requested
        trimmed = []
        for g in short:
            rows = []
            for x in g["rows"]:
                if x["no"] not in req and any((x["no"], br) in excl for br in ("h2o", "ph")):
                    n = sum(x.get("n_" + br, 0) for br in ("h2o", "ph") if (x["no"], br) not in excl)
                    left = n - x.get("h2o", 0) - x.get("ph", 0)
                    if left < 0.5:
                        continue
                    x = dict(x, need=int(left + 0.5))
                rows.append(x)
            trimmed.append(dict(g, rows=rows))
        short = trimmed

    sup = _supply()
    moving = {r["no"] for r in sup["send"] + sup["back"] if r.get("req")}   # the other branch covers it

    def dress(x, need):
        q = req.get(x["no"], {})
        need = need + q.get("add", 0)
        if q and need < 1 and x["no"] not in moving:
            need = 1                      # someone asked for it: keep it on the list
        bk = booked.get(x["no"], [])
        return dict(x, need=int(round(need - sum(l.qty or 0 for l in bk))), req=sorted(q.get("br", ())),
                    who=q.get("who", []), urgent=q.get("urgent", False),
                    booked=["%s %d" % (l.wh, l.qty) for l in bk])
    groups = [dict(g, rows=[dress(x, x["need"]) for x in g["rows"]]) for g in short]
    have = {x["no"] for g in groups for x in g["rows"]}
    missing = [no for no in req if no not in have]
    if missing:
        cards = {str(d.get("MEDICINE_NO")): d for (d,) in db.session.query(GalaxyRow.data).filter(
            GalaxyRow.source_table == "MEDICINE_CARD", GalaxyRow.data["MEDICINE_NO"].as_string().in_(missing))}
        agents = dict(galaxy.agents_list())
        byag = {g["agent"]: g for g in groups}
        for no in missing:
            d = cards.get(no)
            if not d:
                continue
            ag = galaxy._no(d)
            g = byag.get(ag)
            if g is None:
                g = byag[ag] = {"agent": ag, "name": agents.get(ag) or "بدون مورد", "rows": []}
                groups.append(g)
            st, sl = galaxy.item_stock(no), galaxy.item_sales(no)
            g["rows"].append(dress({"no": no, "name": (d.get("TRADE_NAME") or no).strip(), "h2o": st["h2o"],
                                    "ph": st["ph"], "h2o_30": sl["h2o"], "ph_30": sl["ph"]}, 0))
    cut = _cut()
    for g in groups:
        g["rows"] = [x for x in g["rows"] if x["need"] >= 1 and x["no"] not in cut]
        g["rows"].sort(key=lambda x: (not x["urgent"], x["name"].lower()))
        g["urgent"] = any(x["urgent"] for x in g["rows"])
    groups = [g for g in groups if g["rows"]]
    groups.sort(key=lambda g: (not g["urgent"], -len(g["rows"]), g["name"]))
    return groups


def _late_orders():
    try:
        from . import orders
        return orders.late_count()
    except Exception:   # never break the home screen over this count
        return 0


def _postpone_wa(c):
    """WhatsApp link with the ready postponement message to the supplier's rep."""
    from urllib.parse import quote
    from . import galaxy
    from .models import Setting
    name = dict(galaxy.agents_list()).get(c.agent_no, c.agent_no)
    from . import msgs
    rep = db.session.get(Setting, "rep:" + name)
    return msgs.link(rep.value if rep else "", msgs.text("postpone", **{
        "رقم الشيك": c.number, "المبلغ": "%.2f" % c.amount, "الاستحقاق": c.due_date.strftime("%d/%m/%Y"),
        "التاريخ الجديد": c.ask_date.strftime("%d/%m/%Y"), "المورد": name}))


@bp.route("/home/task", methods=["POST"])
@login_required
def home_task():
    """Admin phone -> PC home note (edit / print cheque, review account); or mark one done."""
    if current_user.role != "admin":
        abort(403)
    from .models import HomeTask
    f = request.form
    if f.get("done"):
        t = db.session.get(HomeTask, int(f["done"])) or abort(404)
        t.done = True
        db.session.commit()
        return redirect(url_for("main.screen", name="Main"))
    if f.get("kind") in ("تعديل شيك", "طباعة شيك", "مراجعة الحساب"):
        db.session.add(HomeTask(kind=f["kind"], agent_no=f.get("a") or None, text=(f.get("pre", "") + (f.get("text") or ""))[:300],
                                by=current_user.name))
        db.session.commit()
        flash("تمت الإضافة للمهام ✓")
    if f.get("back") == "AdminSupplier":
        return redirect(url_for("main.screen", name="AdminSupplier", a=f.get("a"), tab="stmt"))
    return redirect(url_for("main.screen", name=f.get("back") or "Admin"))
