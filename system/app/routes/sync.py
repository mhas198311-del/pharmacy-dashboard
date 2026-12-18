"""Read-only Galaxy sync intake (/ingest), small JSON lookups and the sync status page."""
from .base import *  # noqa: F401,F403  (bp, db, flask helpers, models used everywhere)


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
        h = row.pop("_h", None)          # the sync PC's fingerprint of the row (new sync, 18-12)
        rk = "|".join(str(row.get(k, "")) for k in key_cols)[:160]
        recs[rk] = {"source_table": table, "row_key": rk, "data": row, "row_hash": (str(h)[:40] if h else None)}
    now = db.session.query(db.func.now()).scalar()
    if recs:
        vals = [dict(r, synced_at=now) for r in recs.values()]
        if db.engine.dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
            st = insert(GalaxyRow.__table__).values(vals)
            db.session.execute(st.on_conflict_do_update(
                index_elements=["source_table", "row_key"],
                set_={"data": st.excluded.data, "synced_at": st.excluded.synced_at,
                      "row_hash": st.excluded.row_hash}))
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
    if table == "FP_LOG":   # fingerprint punches, sent every minute: no log line, no cache reset
        from ..staff import apply_fingerprints
        return {"ok": True, "table": table, "days": apply_fingerprints()}, 200
    from datetime import datetime
    p = request.get_json(force=True, silent=True) or {}
    seen = int(p.get("rows") or 0)
    note = str(p.get("note") or "")[:200]
    q = GalaxyRow.query.filter(GalaxyRow.source_table == table)
    prev = SyncLog.query.filter_by(source_table=table).order_by(SyncLog.id.desc()).first()
    base = prev.rows if prev and prev.rows else q.count()
    pruned = 0
    since = p.get("since")
    if p.get("mode") == "delta":
        # New sync (18-12): the PC sent only new/changed rows and lists the keys that
        # no longer exist. Same safety as before: a run that read under half of the
        # previous one deletes nothing.
        gone = p.get("gone") or []
        gone = [str(k)[:160] for k in ([gone] if isinstance(gone, str) else gone)]
        if gone and seen * 2 >= base:
            for i in range(0, len(gone), 1000):
                pruned += q.filter(GalaxyRow.row_key.in_(gone[i:i + 1000])).delete(synchronize_session=False)
        elif gone:
            note = (note + " · ما انحذف شي (قراءة ناقصة؟)").strip(" ·")
        changed = int(p.get("changed") or 0) + pruned
        note = (note + " · تغيّر %d" % changed + (" · انحذف %d" % pruned if pruned else "")).strip(" ·")
        db.session.add(SyncLog(source_table=table, rows=seen, note=note[:255], changed=changed))
        db.session.commit()
        if changed:
            warm_later(current_app._get_current_object())
        return {"ok": True, "table": table, "pruned": pruned, "changed": changed}, 200
    if since and seen and seen * 2 >= base:
        cut = datetime.fromisoformat(since)
        pruned = q.filter(GalaxyRow.synced_at < cut).delete(synchronize_session=False)
    elif since and seen:
        note = (note + " · ما انحذف شي (قراءة ناقصة؟)").strip(" ·")
    if pruned:
        note = (note + " · انحذف %d" % pruned).strip(" ·")
    db.session.add(SyncLog(source_table=table, rows=seen, note=note))
    db.session.commit()
    warm_later(current_app._get_current_object())
    return {"ok": True, "table": table, "pruned": pruned}, 200


@bp.route("/ingest/<table>/hashes")
def ingest_hashes(table):
    """What we hold of one table, as "row key<TAB>row fingerprint" lines, so the
    sync PC sends only the rows that are new or changed (and the keys that are
    gone). Rows from the old full sync have no fingerprint yet: sent once more."""
    if not INGEST_TOKEN or request.headers.get("X-Sync-Token") != INGEST_TOKEN:
        abort(401)
    rows = db.session.query(GalaxyRow.row_key, GalaxyRow.row_hash).filter(GalaxyRow.source_table == table)
    body = "".join("%s\t%s\n" % (k, h or "") for k, h in rows)
    return current_app.response_class(body, mimetype="text/plain; charset=utf-8")


_WARM = {}


def warm_later(app, wait=120):
    """Two minutes after the last table of a sync (or a list upload), work out the
    shortages and warehouse offers once in the background, so the first person to
    open orders or matching doesn't wait 10+ seconds for it."""
    import threading
    t = _WARM.get("t")
    if t:
        t.cancel()

    def run():
        try:
            with app.app_context():
                from .. import galaxy, matching
                short = galaxy.cached(galaxy.shortages)
                matching.offers_and_suggestions(short)
                matching.offers_and_suggestions(_with_requests(short))
                from .. import insurance
                insurance.late_count()
                for fn in (galaxy.marketing_candidates, galaxy._gmoves, galaxy._agents_by_no, galaxy._pending_vouchers, galaxy.other_counts, _agent_bonus):
                    galaxy.cached(fn)               # admin phone: suppliers list and supplier page
                for g in short:                     # each supplier page with shortages, ready before it is opened
                    galaxy.cached(galaxy.supplier_stock, g["agent"])
                    galaxy.cached(galaxy.pending_returns, g["agent"])
        except Exception:                       # warming is only a speed-up
            app.logger.exception("warm-up failed")
    _WARM["t"] = threading.Timer(wait, run)
    _WARM["t"].daemon = True
    _WARM["t"].start()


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


@bp.route("/api/stock/<no>")
@login_required
def api_stock(no):
    """Boxes on sale (places 1 + 3) per branch for one item."""
    from .. import galaxy
    return galaxy.item_stock(no)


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


# helpers from other sections (imported last so sections can use each other)
from .orders import _with_requests  # noqa: E402
from .admin import _agent_bonus  # noqa: E402
