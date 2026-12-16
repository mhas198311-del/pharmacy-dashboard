"""Orders, shortages, N/A and postponed items, item requests state."""
from .base import *  # noqa: F401,F403  (bp, db, flask helpers, models used everywhere)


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
    from ..models import OrderLine, PriceRow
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
    from ..models import ItemRequest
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
    from .. import galaxy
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
    from ..models import ItemRequest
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
    from ..models import ItemRequest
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
    from ..models import ItemRequest, OrderLine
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
    from ..models import OrderLine, PriceRow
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
    from .. import matching
    return {"rows": [{"id": r.id, "wh": r.wh, "name": r.name, "exp": r.exp or "", "unit": r.unit,
                      "bonus": r.bonus or "", "cash": r.cash} for r in matching.search_rows(request.args.get("q", ""))]}


@bp.route("/orders/remark", methods=["POST"])
@login_required
def order_remark():
    """Arrival remark: حفظ = goes to the supplier's rep notes, تخطي = dropped."""
    if current_user.role != "admin":
        abort(403)
    from ..models import ArrivalCheck, SupplierNote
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
    from ..models import OrderLine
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
    from ..models import OrderLine, Setting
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
        from .. import msgs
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
    from ..models import OrderLine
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
    from ..models import Setting
    db.session.merge(Setting(key="rep:" + request.form["wh"], value=request.form.get("phone", "").strip()))
    db.session.commit()
    return _orders_back(request.form.get("tab", "orders"))


def _req_tuple():
    """Open staff requests as (no, branch key, extra qty) for galaxy.supply."""
    from ..models import ItemRequest
    return tuple(sorted((str(r.medicine_no), "ph" if r.branch == "Pharmacity" else "h2o",
                         (r.qty or 1) if r.mode == "custom" else 0)
                        for r in ItemRequest.query.filter(ItemRequest.medicine_no.isnot(None), ItemRequest.status == "open")))


def _supply():
    from .. import galaxy
    return galaxy.without_excluded(galaxy.cached(galaxy.supply, None, _req_tuple()), requested=_requested())


def _cut():
    """N/A (مقطوع) marks still in force, {item: CutItem}. A mark ends by itself
    once the item is on a warehouse list uploaded after it (linked row) or on
    a purchase invoice dated after it."""
    from datetime import datetime, date
    from flask import g
    from .. import galaxy, orders
    from ..models import CutItem, MatchLink, PriceList, PriceRow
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
    ended = []
    for no, c in list(marks.items()):
        at = c.at or datetime.utcnow()
        if (c.until and today >= c.until) or bought.get(no, "") >= at.date().isoformat() or \
                (not c.until and listed.get(no) and listed[no] > at):      # postponed: new lists don't end it
            ended.append(no)
            del marks[no]
    if ended:      # by query: two screens opening together may both end the same mark
        CutItem.query.filter(CutItem.medicine_no.in_(ended)).delete(synchronize_session=False)
        db.session.commit()
    return marks


@bp.route("/cut", methods=["POST"])
@login_required
def cut_item():
    """N/A button: mark an item مقطوع, or bring it back to the shortages."""
    if current_user.role != "admin":
        abort(403)
    from ..models import CutItem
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
    from ..models import OrderLine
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
    from ..models import ItemRequest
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
    from .. import galaxy, orders
    from ..models import ItemRequest, User
    from .. import attach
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
