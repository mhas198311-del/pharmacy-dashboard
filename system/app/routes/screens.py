"""/s/<name>: builds the data of every screen (one block per screen)."""
from .base import *  # noqa: F401,F403  (bp, db, flask helpers, models used everywhere)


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
    from ..staff import screen_ctx
    ctx.update(screen_ctx(name))
    if name in ("Community", "Chat"):
        from .. import community
        ctx.update(community.screen_ctx(name))
    if name == "Main":
        from datetime import date, datetime, timedelta
        from .. import galaxy
        from ..models import Cheque, StaffRequest, TimeEntry, ItemRequest, Offer, HomeTask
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
            from .. import orders as _o
            ctx["order_rem"] = _o.reminders()
        except Exception:
            ctx["order_rem"] = []
        ctx["task_names"] = dict(galaxy.agents_list()) if ctx["tasks"] else {}
        ctx.update(_home_cards())          # the same cards as the admin phone home, bigger (mohamad 18-12)
    if name == "PCReports":
        from datetime import date
        from .. import galaxy
        from ..cheques import STATUSES
        from ..models import Cheque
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
        from .. import galaxy
        from ..models import Offer
        ctx["mk_tab"] = request.args.get("tab", "cand")
        done = {(o.medicine_no, o.branch, o.expiry) for o in Offer.query.filter(Offer.status != "ended")}
        cands, ctx["alone"] = galaxy.cached(galaxy.marketing_candidates)
        ctx["cands"] = [c for c in cands if (c["no"], c["branch"], c["exp"]) not in done]
        ctx["offers"] = Offer.query.filter_by(status="on").order_by(Offer.expiry).all()
    if name == "PCLists":
        from .. import matching, pricelists
        ctx["lists"] = matching.lists_summary()
        ctx["whs"] = [w.name for w in matching.warehouses()]
        ctx["show_fields"], ctx["show_default"] = pricelists.FIELDS, pricelists.SHOW_DEFAULT
        from .. import galaxy
        ctx["agents"] = galaxy.agents_list()
        tw = request.args.get("tpl")
        if tw:
            from ..models import PriceList
            pl = PriceList.query.filter_by(wh=tw).filter(PriceList.raw.isnot(None)).order_by(PriceList.at.desc()).first()
            ctx["tpl_wh"] = tw
            pdf = matching.pdf_file(tw)
            ctx["tpl_pw"], ctx["tpl_pages"] = pricelists.page_png(pdf, picture=False)[1:] if pdf else (0, 0)
            ctx["tpl_p"] = min(request.args.get("p", 0, type=int), max(ctx["tpl_pages"] - 1, 0))
            import json
            from ..models import Warehouse
            w = db.session.get(Warehouse, tw)
            ctx["tpl_cuts"] = (json.loads(w.tpl).get("xcuts") or {}) if w and w.tpl else {}
            ctx["cut_fields"], ctx["builtin"] = pricelists.CUT_FIELDS, tw in pricelists.WAREHOUSES
    if name == "PCMatching":
        from .. import galaxy, matching
        offers, sugg = matching.offers_and_suggestions(galaxy.cached(galaxy.shortages))
        ctx["sugg"] = sugg
        ctx["linked_today"] = MatchLink.query.filter(
            MatchLink.at >= __import__("datetime").datetime.utcnow().replace(hour=0, minute=0)).count()
    if name == "PCOrders":
        from datetime import date, timedelta
        from .. import galaxy
        from .. import matching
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
        from ..models import OrderLine, ItemRequest, Setting, User as U
        ctx["po_tab"] = request.args.get("tab", "short")
        drafts = OrderLine.query.filter_by(status="draft").order_by(OrderLine.wh, OrderLine.name).all()
        groups = {}
        for l in drafts:
            l.wa = "%s × %d%s" % (l.wh_name or l.name, l.qty, (" (+%s)" % l.bonus) if l.bonus else "")
            groups.setdefault(l.wh, []).append(l)
        ctx["drafts"], ctx["drafts_count"] = sorted(groups.items()), len(drafts)
        ctx["ordered"] = {l.medicine_no for l in drafts}
        from .. import orders as _ord
        ctx["arrivals"] = _ord.sent_orders()
        ctx["late_orders"] = sum(1 for g in ctx["arrivals"] if g["late"])
        ctx["draft_info"] = {d["wh"]: d for d in _ord.drafts()}
        ctx["agent_bonus"] = {(ag, no): d for ag, m in galaxy.cached(_agent_bonus).items() for no, d in m.items()} if ctx["po_tab"] == "short" else {}
        ctx["reps"] = {k[4:]: v for k, v in db.session.query(Setting.key, Setting.value).filter(Setting.key.like("rep:%"))}
        ctx["transfer"] = _supply()
        from ..models import SupplyMark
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
        from .. import galaxy, cheques as chq
        from ..models import Cheque
        allc = Cheque.query.order_by(Cheque.number.desc()).all()
        st = request.args.get("status", "")
        ctx["sup_names"] = {s["no"]: s["name"] for s in galaxy.suppliers()}
        ctx["cheques"] = [c for c in allc if not st or c.status == st]
        ctx["status"], ctx["statuses"] = st, chq.STATUSES
        ctx["seq_note"], ctx["seq_ok"] = chq.sequence_note(allc)
        ctx["bank"] = chq.bank_balance()
        ctx["days"], ctx["short_from"] = chq.day_by_day(allc, ctx["bank"])
        import json
        from ..models import Obligation, Draft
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
        from .. import insurance as ins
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
            from ..models import InsPayment, InsAlloc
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
        from .. import galaxy, filing, cheques as chq
        from ..models import Cheque, FiledDoc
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
        from .. import galaxy
        ctx["sups"] = galaxy.suppliers()
        pick = request.args.get("agent") or (ctx["sups"][0]["no"] if ctx["sups"] else "")
        ctx["sup"] = galaxy.supplier_detail(pick) if pick else None
        from ..models import Cheque
        ctx["open_cheques"] = Cheque.query.filter(Cheque.agent_no == pick,
                                                  Cheque.status.in_(("صادر", "مسلّم"))).count() if pick else 0
        ctx["tab"] = request.args.get("tab", "statement")
        if ctx["sup"] and ctx["tab"] in ("stock", "expiring"):
            ctx["wh"], ctx["exp"] = galaxy.cached(galaxy.supplier_stock, pick)
        elif ctx["sup"] and ctx["tab"] == "notes":
            from ..models import SupplierNote
            ctx["notes"] = SupplierNote.query.filter_by(agent_no=pick).order_by(SupplierNote.at.desc()).limit(200).all()
        elif ctx["sup"] and ctx["tab"] == "returns":
            ctx["rets"] = galaxy.cached(galaxy.pending_returns, pick)
        elif ctx["sup"] and ctx["tab"] == "short":
            ctx["short"] = next((g for g in galaxy.cached(galaxy.shortages) if g["agent"] == pick), None)
    return render_template("viewer.html", name=name, meta=m, pc_menus=PC_MENUS if m["w"] == 1280 else None,
                           template="screens/%s.html" % name, **ctx)


# helpers from other sections (imported last so sections can use each other)
from .admin import _admin_ctx, _agent_bonus, _late_orders, _home_cards  # noqa: E402
from .insurance import _ins_late  # noqa: E402
from .orders import _cut, _supply, _with_requests  # noqa: E402
