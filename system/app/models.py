from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import UserMixin
from . import db, login_manager


class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(20), unique=True, nullable=False)   # username = phone
    role = db.Column(db.String(20), nullable=False, default="staff")  # staff | admin
    branch = db.Column(db.String(20), nullable=False, default="H2O")  # H2O | Pharmacity
    password_hash = db.Column(db.String(255))                        # null until first login
    active = db.Column(db.Boolean, default=True)
    kind = db.Column(db.String(10), default="أساسي")      # أساسي | بديل
    rate = db.Column(db.Float, default=0.0)                # JOD per hour
    sub_order = db.Column(db.Integer)                      # substitutes' order
    invite_token = db.Column(db.String(40))                # sign-up link until registered
    off_days = db.Column(db.String(20))                    # substitute: weekdays not available, "4,5"
    def_slot = db.Column(db.String(20))                    # default shift, e.g. "H2O A"
    fp_no = db.Column(db.String(12))                       # user number on the H2O fingerprint device
    fp_no2 = db.Column(db.String(12))                      # user number on the Pharmacity fingerprint device

    def set_password(self, pw):
        self.password_hash = generate_password_hash(pw)

    def check_password(self, pw):
        return bool(self.password_hash) and check_password_hash(self.password_hash, pw)

    @property
    def registered(self):
        return self.password_hash is not None


class GalaxyRow(db.Model):
    """Generic read-only mirror of Galaxy data. One JSON row per source record,
    keyed by (source table, row key). Schema never changes -> no migrations."""
    __tablename__ = "galaxy_rows"
    source_table = db.Column(db.String(64), primary_key=True)
    row_key = db.Column(db.String(160), primary_key=True)
    data = db.Column(db.JSON, nullable=False)
    synced_at = db.Column(db.DateTime, server_default=db.func.now())
    row_hash = db.Column(db.String(40))  # the sync PC's fingerprint of the row: unchanged rows aren't sent again


class SyncLog(db.Model):
    """Audit trail of every sync push (mohamad's protection: a visible log)."""
    __tablename__ = "sync_log"
    id = db.Column(db.Integer, primary_key=True)
    at = db.Column(db.DateTime, server_default=db.func.now())
    source_table = db.Column(db.String(64))
    rows = db.Column(db.Integer)
    note = db.Column(db.String(255))
    changed = db.Column(db.Integer)      # rows that changed (new sync only); 0 = nothing new, caches stay


class MatchLink(db.Model):
    """A confirmed link from a supplier's raw item name to one of our Galaxy
    items (or a decision to ignore it). Saved forever, so the next supplier
    list recognises the same name on its own."""
    __tablename__ = "match_links"
    id = db.Column(db.Integer, primary_key=True)
    supplier = db.Column(db.String(120), default="")      # supplier/warehouse the name came from
    raw_name = db.Column(db.String(255), nullable=False)   # the supplier's own text
    medicine_no = db.Column(db.String(32))                 # our MEDICINE_CARD item (null if ignored)
    status = db.Column(db.String(16), default="linked")    # linked | ignored | rejected
    code = db.Column(db.String(20))                        # warehouse's own item code
    at = db.Column(db.DateTime, server_default=db.func.now())
    by = db.Column(db.String(120))
    __table_args__ = (db.UniqueConstraint("supplier", "raw_name",
                                          name="uq_match_supplier_name"),)


class SupplierTerm(db.Model):
    """Per-supplier settings (row "*" = default for all): credit age in days,
    counted from the invoice ("inv") or from the statement date ("stmt");
    statement day of month (e.g. 5 = from the 5th to the 5th); order-month
    start day (shortages cover until next month's start + 7 days)."""
    __tablename__ = "supplier_terms"
    agent_no = db.Column(db.String(32), primary_key=True)
    days = db.Column(db.Integer)
    basis = db.Column(db.String(8))
    stmt_day = db.Column(db.Integer)
    order_day = db.Column(db.Integer)


class SupplierOpening(db.Model):
    """Opening balance mohamad enters per supplier (the pharmacy program's own
    balances are not accurate). Balance = this + credit invoices - official
    returns after its date - our payments."""
    __tablename__ = "supplier_openings"
    agent_no = db.Column(db.String(32), primary_key=True)
    amount = db.Column(db.Float, nullable=False, default=0.0)
    date = db.Column(db.Date, nullable=False)
    by = db.Column(db.String(120))
    at = db.Column(db.DateTime, server_default=db.func.now())


class Cheque(db.Model):
    """Payment cheque to a supplier, entered in our system (the pharmacy
    program has no cheques). Status: صادر، مسلّم، مصروف، راجع، ملغى."""
    __tablename__ = "cheques"
    id = db.Column(db.Integer, primary_key=True)
    number = db.Column(db.String(20), nullable=False)
    agent_no = db.Column(db.String(32), nullable=False)
    amount = db.Column(db.Float, nullable=False, default=0.0)
    due_date = db.Column(db.Date, nullable=False)
    kind = db.Column(db.String(10), default="مطبوع")      # مطبوع | يدوي
    status = db.Column(db.String(12), default="صادر")
    by = db.Column(db.String(120))
    at = db.Column(db.DateTime, server_default=db.func.now())
    ask_date = db.Column(db.Date)     # postponement asked, waiting for the company
    old_due = db.Column(db.Date)      # original date once a postponement was approved
    payee = db.Column(db.String(120))  # cheque to someone who is not a supplier (agent_no empty)


class Obligation(db.Model):
    """A monthly payment that is not a cheque (loan, rent, salaries, visa...),
    shown day by day with the cheques. deferred = still owed, but not now."""
    __tablename__ = "obligations"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    amount = db.Column(db.Float, nullable=False, default=0.0)
    day = db.Column(db.Integer, default=1)            # day of the month
    until = db.Column(db.Date)                        # last month it is paid (empty = open)
    deferred = db.Column(db.Boolean, default=False)
    note = db.Column(db.String(200))


class Draft(db.Model):
    """A file read and waiting for mohamad's review (e.g. the cheques Excel)."""
    __tablename__ = "drafts"
    key = db.Column(db.String(40), primary_key=True)
    data = db.Column(db.Text)
    at = db.Column(db.DateTime, server_default=db.func.now())


class HomeTask(db.Model):
    """A note from the admin phone to the PC home: edit / print a cheque,
    review a supplier account."""
    __tablename__ = "home_tasks"
    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(30), nullable=False)
    agent_no = db.Column(db.String(32))
    text = db.Column(db.String(300))
    by = db.Column(db.String(120))
    at = db.Column(db.DateTime, server_default=db.func.now())
    done = db.Column(db.Boolean, default=False)


class SupplierPage(db.Model):
    """Fixed filing place per supplier, e.g. "3/24" = file 3, page 24."""
    __tablename__ = "supplier_pages"
    agent_no = db.Column(db.String(32), primary_key=True)
    page = db.Column(db.String(20), nullable=False)


class Receipt(db.Model):
    """Supplier receipt (وصل قبض) for a payment: cheque or cash."""
    __tablename__ = "receipts"
    id = db.Column(db.Integer, primary_key=True)
    agent_no = db.Column(db.String(32), nullable=False)
    number = db.Column(db.String(30))
    date = db.Column(db.Date, nullable=False)
    amount = db.Column(db.Float, nullable=False)
    method = db.Column(db.String(60))                    # "شيك 004530" | "نقدي"
    cheque_id = db.Column(db.Integer)
    by = db.Column(db.String(120))
    at = db.Column(db.DateTime, server_default=db.func.now())


class FiledDoc(db.Model):
    """A paper that was put in its file. kind: inv | ret | rcpt."""
    __tablename__ = "filed_docs"
    kind = db.Column(db.String(8), primary_key=True)
    key = db.Column(db.String(120), primary_key=True)
    by = db.Column(db.String(120))
    at = db.Column(db.DateTime, server_default=db.func.now())


class Holiday(db.Model):
    __tablename__ = "holidays"
    day = db.Column(db.Date, primary_key=True)
    name = db.Column(db.String(80))


class OnCall(db.Model):
    """A pharmacy on duty on a Friday, from the on-call Excel the admin uploads in
    PC settings (mohamad 18-12); staff see it in their shifts screen, admin in staff."""
    __tablename__ = "oncall"
    id = db.Column(db.Integer, primary_key=True)
    day = db.Column(db.Date, index=True)
    pharmacy = db.Column(db.String(160))
    phone = db.Column(db.String(80))
    area = db.Column(db.String(160))


class Shift(db.Model):
    """Who works a slot (H2O A/B, Pharmacity A/B) on a day, and when."""
    __tablename__ = "shifts"
    id = db.Column(db.Integer, primary_key=True)
    day = db.Column(db.Date, nullable=False)
    slot = db.Column(db.String(20), nullable=False)
    user_id = db.Column(db.Integer, nullable=False)
    start = db.Column(db.String(5), default="08:00")
    end = db.Column(db.String(5), default="14:00")
    replaces = db.Column(db.Integer)                       # user id of the absent employee
    __table_args__ = (db.UniqueConstraint("day", "slot", name="uq_shift_day_slot"),)


class TimeEntry(db.Model):
    """Worked time for one day. Until the fingerprint device is linked, staff
    enter it from the phone and the admin approves; admin entries are approved."""
    __tablename__ = "time_entries"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, nullable=False)
    day = db.Column(db.Date, nullable=False)
    time_in = db.Column(db.String(5))
    time_out = db.Column(db.String(5))
    status = db.Column(db.String(10), default="pending")  # pending | approved | rejected
    at = db.Column(db.DateTime, server_default=db.func.now())

    @property
    def hours(self):
        try:
            h1, m1 = map(int, self.time_in.split(":"))
            h2, m2 = map(int, self.time_out.split(":"))
        except (AttributeError, ValueError):
            return 0.0
        mins = (h2 * 60 + m2) - (h1 * 60 + m1)
        if mins < 0:
            mins += 24 * 60                                 # past midnight
        return round(mins / 60.0, 2)


class StaffRequest(db.Model):
    """Leave, salary withdrawal, punch correction, shift swap: waits for the admin."""
    __tablename__ = "staff_requests"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, nullable=False)
    kind = db.Column(db.String(12), nullable=False)       # leave | withdraw | punch | swap
    day = db.Column(db.Date)
    amount = db.Column(db.Float)
    text = db.Column(db.String(255))
    other_user = db.Column(db.Integer)                     # swap partner / substitute
    status = db.Column(db.String(10), default="pending")  # offer | nosub | pending | approved | rejected
    deadline = db.Column(db.DateTime)                      # Amman time the asked substitute must answer by
    tried = db.Column(db.String(120))                      # substitutes who said no / did not answer
    at = db.Column(db.DateTime, server_default=db.func.now())


class PayAdjust(db.Model):
    """Bonus (+) or deduction (-) the admin adds to a month's pay."""
    __tablename__ = "pay_adjusts"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, nullable=False)
    day = db.Column(db.Date, nullable=False)
    amount = db.Column(db.Float, nullable=False)
    note = db.Column(db.String(120))


class StaffNote(db.Model):
    """Note to a shift slot (handover), to one employee, or to the admin."""
    __tablename__ = "staff_notes"
    id = db.Column(db.Integer, primary_key=True)
    target_kind = db.Column(db.String(8), nullable=False)  # slot | user | admin
    target = db.Column(db.String(30))                       # slot name or user id
    day = db.Column(db.Date)                                # a shift note: that shift on this day only (15-12)
    text = db.Column(db.String(500), nullable=False)
    by_id = db.Column(db.Integer)
    at = db.Column(db.DateTime, server_default=db.func.now())
    read_at = db.Column(db.DateTime)


class ItemRequest(db.Model):
    """Staff item request (To Do): joins the shortages list directly."""
    __tablename__ = "item_requests"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer)
    branch = db.Column(db.String(20))
    medicine_no = db.Column(db.String(32))                 # null = new item
    name_text = db.Column(db.String(160))
    qty = db.Column(db.Integer, default=1)
    urgent = db.Column(db.Boolean, default=False)
    customer = db.Column(db.String(120))                   # unusual quantity for a customer
    phone = db.Column(db.String(30))                       # optional, e.g. the customer's phone (13-12)
    note = db.Column(db.String(300))                       # optional line
    mode = db.Column(db.String(10), default="regular")     # regular = sales decide | custom = qty on top of sales
    status = db.Column(db.String(12), default="open")      # open | ordered | arrived | closed
    at = db.Column(db.DateTime, server_default=db.func.now())


class CutItem(db.Model):
    """An item marked N/A (مقطوع, mohamad 13-12): out of the shortages until it
    shows on a warehouse list uploaded after the mark or on a purchase invoice
    dated after it, or the admin brings it back."""
    __tablename__ = "cut_items"
    medicine_no = db.Column(db.String(32), primary_key=True)
    name = db.Column(db.String(200))
    agent_no = db.Column(db.String(32), index=True)
    agent_name = db.Column(db.String(200))
    by = db.Column(db.String(120))
    at = db.Column(db.DateTime, server_default=db.func.now())
    until = db.Column(db.Date)                             # set = postponed (مؤجل) until this day, not N/A


class SupplyMark(db.Model):
    """Transfer list line handled by an employee on a day (mohamad 13-12):
    done (with the quantity sent) or deleted; a changed quantity or a delete
    carries a reason, shown to the admin on the PC transfer tab."""
    __tablename__ = "supply_marks"
    id = db.Column(db.Integer, primary_key=True)
    day = db.Column(db.Date, nullable=False, index=True)
    way = db.Column(db.String(5), nullable=False)          # send (H2O -> Pharmacity) | back
    medicine_no = db.Column(db.String(32), nullable=False)
    name = db.Column(db.String(160))
    plan = db.Column(db.Integer)                           # what the list said
    qty = db.Column(db.Integer)                            # what was sent
    state = db.Column(db.String(8), default="done")        # done | deleted
    reason = db.Column(db.String(200))
    user_id = db.Column(db.Integer)
    at = db.Column(db.DateTime, server_default=db.func.now())


class ExcludedItem(db.Model):
    """Staff exception list (agreement: "قائمة استثناء"): the item stays out of
    the shortages and the supply list for that branch unless someone requests
    it. Active at once; only the admin removes it."""
    __tablename__ = "excluded_items"
    id = db.Column(db.Integer, primary_key=True)
    medicine_no = db.Column(db.String(32), nullable=False, index=True)
    name = db.Column(db.String(160))
    branch = db.Column(db.String(20), nullable=False)       # H2O | Pharmacity
    reason = db.Column(db.String(160))
    user_id = db.Column(db.Integer)
    at = db.Column(db.DateTime, server_default=db.func.now())


class Setting(db.Model):
    """Small key/value settings (e.g. current bank balance)."""
    __tablename__ = "settings"
    key = db.Column(db.String(64), primary_key=True)
    value = db.Column(db.Text)


@login_manager.user_loader
def load_user(user_id):
    u = db.session.get(User, int(user_id))
    return u if u and u.active is not False else None     # a stopped account is logged out


def migrate():
    """Add columns that create_all cannot add to existing tables."""
    from sqlalchemy import text, inspect
    have = {c["name"] for c in inspect(db.engine).get_columns("users")}
    add = {"kind": "VARCHAR(10)", "rate": "FLOAT", "sub_order": "INTEGER",
           "invite_token": "VARCHAR(40)", "off_days": "VARCHAR(20)", "def_slot": "VARCHAR(20)", "fp_no": "VARCHAR(12)", "fp_no2": "VARCHAR(12)"}
    with db.engine.begin() as con:
        for col, typ in add.items():
            if col not in have:
                con.execute(text("ALTER TABLE users ADD COLUMN %s %s" % (col, typ)))
        pr = {c["name"] for c in inspect(db.engine).get_columns("price_rows")}
        for col, typ in (("tax", "INTEGER"), ("line", "VARCHAR(300)")):
            if col not in pr:
                con.execute(text("ALTER TABLE price_rows ADD COLUMN %s %s" % (col, typ)))
        if "show" not in {c["name"] for c in inspect(db.engine).get_columns("warehouses")}:
            con.execute(text("ALTER TABLE warehouses ADD COLUMN show VARCHAR(200)"))
        pl = {c["name"] for c in inspect(db.engine).get_columns("price_lists")}
        if "raw" not in pl:
            con.execute(text("ALTER TABLE price_lists ADD COLUMN raw TEXT"))
        if "unread" not in pl:
            con.execute(text("ALTER TABLE price_lists ADD COLUMN unread INTEGER DEFAULT 0"))
        ir = {c["name"] for c in inspect(db.engine).get_columns("item_requests")}
        if "mode" not in ir:
            con.execute(text("ALTER TABLE item_requests ADD COLUMN mode VARCHAR(10) DEFAULT 'regular'"))
        if "day" not in {c["name"] for c in inspect(db.engine).get_columns("staff_notes")}:
            con.execute(text("ALTER TABLE staff_notes ADD COLUMN day DATE"))
        for col, typ in (("phone", "VARCHAR(30)"), ("note", "VARCHAR(300)")):
            if col not in ir:
                con.execute(text("ALTER TABLE item_requests ADD COLUMN %s %s" % (col, typ)))
        sn = {c["name"] for c in inspect(db.engine).get_columns("supplier_notes")}
        for col, typ in (("by_id", "INTEGER"), ("done", "BOOLEAN DEFAULT FALSE"), ("session_id", "INTEGER")):
            if col not in sn:
                con.execute(text("ALTER TABLE supplier_notes ADD COLUMN %s %s" % (col, typ)))
        if db.engine.dialect.name == "postgresql" and [c for c in inspect(db.engine).get_columns("settings")
                                                        if c["name"] == "value" and getattr(c["type"], "length", None)]:
            con.execute(text("ALTER TABLE settings ALTER COLUMN value TYPE TEXT"))   # long WhatsApp texts
        if "until" not in {c["name"] for c in inspect(db.engine).get_columns("cut_items")}:
            con.execute(text("ALTER TABLE cut_items ADD COLUMN until DATE"))
        if "changed" not in {c["name"] for c in inspect(db.engine).get_columns("sync_log")}:
            con.execute(text("ALTER TABLE sync_log ADD COLUMN changed INTEGER"))
        if "row_hash" not in {c["name"] for c in inspect(db.engine).get_columns("galaxy_rows")}:
            con.execute(text("ALTER TABLE galaxy_rows ADD COLUMN row_hash VARCHAR(40)"))
        if db.engine.dialect.name == "postgresql":   # one item's stock / sales on the phone (18-12)
            con.execute(text("CREATE INDEX IF NOT EXISTS ix_galaxy_medno ON galaxy_rows "
                             "(source_table, (data->>'MEDICINE_NO'))"))
        if "reply_to" not in {c["name"] for c in inspect(db.engine).get_columns("chat_messages")}:
            con.execute(text("ALTER TABLE chat_messages ADD COLUMN reply_to INTEGER"))
            con.execute(text("ALTER TABLE chat_messages ADD COLUMN deleted BOOLEAN DEFAULT FALSE"))
        if "members" not in {c["name"] for c in inspect(db.engine).get_columns("topics")}:
            con.execute(text("ALTER TABLE topics ADD COLUMN members VARCHAR(500)"))
        sr = {c["name"] for c in inspect(db.engine).get_columns("staff_requests")}
        if "deadline" not in sr:
            con.execute(text("ALTER TABLE staff_requests ADD COLUMN deadline TIMESTAMP"))
        if "tried" not in sr:
            con.execute(text("ALTER TABLE staff_requests ADD COLUMN tried VARCHAR(120)"))
        ch = {c["name"] for c in inspect(db.engine).get_columns("cheques")}
        for col in ("ask_date", "old_due"):
            if col not in ch:
                con.execute(text("ALTER TABLE cheques ADD COLUMN %s DATE" % col))
        if "payee" not in ch:
            con.execute(text("ALTER TABLE cheques ADD COLUMN payee VARCHAR(120)"))
        if "detail" not in {c["name"] for c in inspect(db.engine).get_columns("ins_payments")}:
            con.execute(text("ALTER TABLE ins_payments ADD COLUMN detail TEXT"))
        if "code" not in {c["name"] for c in inspect(db.engine).get_columns("match_links")}:
            con.execute(text("ALTER TABLE match_links ADD COLUMN code VARCHAR(20)"))
        if "ended_at" not in {c["name"] for c in inspect(db.engine).get_columns("offers")}:
            con.execute(text("ALTER TABLE offers ADD COLUMN ended_at DATE"))


DEMO_PHONES = ("0791234567", "0785551203", "0772208841")


def seed_if_empty():
    """Seed demo users so the prototype is usable. Real staff come from Settings later.
    Once a real admin exists the demo accounts are stopped (mohamad 10-12: their
    password had been shown on the login page)."""
    if User.query.first():
        if User.query.filter(User.role == "admin", User.active.isnot(False), ~User.phone.in_(DEMO_PHONES)).first():
            for u in User.query.filter(User.phone.in_(DEMO_PHONES), User.active.isnot(False)).all():
                u.active, u.password_hash, u.invite_token = False, None, None
            db.session.commit()
        return
    demo = [
        ("محمد", "0791234567", "admin", "H2O", "12345678"),
        ("أحمد", "0785551203", "staff", "H2O", "12345678"),
        ("ليث", "0772208841", "staff", "Pharmacity", None),  # not registered yet
    ]
    for name, phone, role, branch, pw in demo:
        u = User(name=name, phone=phone, role=role, branch=branch)
        if pw:
            u.set_password(pw)
        db.session.add(u)
    db.session.commit()


class Offer(db.Model):
    """Near-expiry shelf item put on discount (marketing)."""
    __tablename__ = "offers"
    id = db.Column(db.Integer, primary_key=True)
    medicine_no = db.Column(db.String(32), nullable=False)
    name = db.Column(db.String(160))
    branch = db.Column(db.String(20))
    expiry = db.Column(db.String(10))
    qty = db.Column(db.Float)
    pct = db.Column(db.Integer, default=25)
    status = db.Column(db.String(10), default="on")         # on | ended | skip
    at = db.Column(db.DateTime, server_default=db.func.now())
    ended_at = db.Column(db.Date)                           # sales rate ignores the clearance for 2 months after


class Warehouse(db.Model):
    """A warehouse (وسيط) whose price lists are uploaded. The ten built-in ones
    use the ported parser; a new one needs a column template (tpl, JSON:
    {"code": i, "name": i, "exp": i, "price": i, "bonus": i, "disc": i})."""
    __tablename__ = "warehouses"
    name = db.Column(db.String(40), primary_key=True)
    active = db.Column(db.Boolean, default=True)
    agent_no = db.Column(db.String(32))                    # the same supplier in the pharmacy program
    tpl = db.Column(db.Text)
    show = db.Column(db.String(200))                       # item info shown on the phone (FIELDS keys, comma list)


class PriceList(db.Model):
    """One uploaded warehouse price list (only the latest one's rows are kept)."""
    __tablename__ = "price_lists"
    id = db.Column(db.Integer, primary_key=True)
    wh = db.Column(db.String(40), nullable=False)
    filename = db.Column(db.String(200))
    rows = db.Column(db.Integer, default=0)
    by = db.Column(db.String(120))
    at = db.Column(db.DateTime, server_default=db.func.now())
    raw = db.Column(db.Text)                               # layout text (kept for re-reading with a template)
    unread = db.Column(db.Integer, default=0)


class PriceRow(db.Model):
    __tablename__ = "price_rows"
    id = db.Column(db.Integer, primary_key=True)
    list_id = db.Column(db.Integer, index=True)
    wh = db.Column(db.String(40), index=True)
    code = db.Column(db.String(20))
    name = db.Column(db.String(200))
    exp = db.Column(db.String(7))                           # YYYY-MM
    bonus = db.Column(db.String(60))                        # "5+1,10+3"
    disc = db.Column(db.Integer, default=0)
    price = db.Column(db.Float)
    unit = db.Column(db.Float)                              # net price per box
    cash = db.Column(db.Boolean, default=False)
    tax = db.Column(db.Integer)                             # tax % when the list has it
    line = db.Column(db.String(300))                        # the item's own text in the PDF


class OrderLine(db.Model):
    """An item put on a warehouse order (draft until sent to the rep)."""
    __tablename__ = "order_lines"
    id = db.Column(db.Integer, primary_key=True)
    medicine_no = db.Column(db.String(32))
    name = db.Column(db.String(200))
    wh = db.Column(db.String(40))
    wh_name = db.Column(db.String(200))                    # the item's name at the warehouse
    qty = db.Column(db.Integer, default=1)
    bonus = db.Column(db.String(20))
    price = db.Column(db.Float)
    status = db.Column(db.String(10), default="draft")     # draft | sent | cancelled
    sent_at = db.Column(db.DateTime)
    by = db.Column(db.String(120))
    at = db.Column(db.DateTime, server_default=db.func.now())


class InsPayment(db.Model):
    """A bank transfer from an insurance company (entered by mohamad)."""
    __tablename__ = "ins_payments"
    id = db.Column(db.Integer, primary_key=True)
    comp = db.Column(db.String(20), nullable=False)        # INSURANCE_COMP_CODE
    amount = db.Column(db.Float, nullable=False)
    day = db.Column(db.Date, nullable=False)
    note = db.Column(db.String(200))
    by = db.Column(db.String(120))
    at = db.Column(db.DateTime, server_default=db.func.now())
    detail = db.Column(db.Text)            # JSON: last uploaded detail file (name, matched, unmatched lines)


class InsAlloc(db.Model):
    """Part of a payment put against one prescription form."""
    __tablename__ = "ins_allocs"
    id = db.Column(db.Integer, primary_key=True)
    payment_id = db.Column(db.Integer, index=True)          # null = imported from the old Excel files
    form = db.Column(db.String(80), index=True)             # GalaxyRow.row_key of INSURANCE_FORMS
    amount = db.Column(db.Float, nullable=False)
    day = db.Column(db.Date)


class InsFormState(db.Model):
    """Decision on a form that wasn't paid in full: objection (claim again) or skip (loss)."""
    __tablename__ = "ins_form_states"
    form = db.Column(db.String(80), primary_key=True)
    state = db.Column(db.String(10), nullable=False)       # objection | skip
    by = db.Column(db.String(120))
    at = db.Column(db.DateTime, server_default=db.func.now())


class Topic(db.Model):
    """A main topic of the H2O community (طلبيات، زبائن، دوام...)."""
    __tablename__ = "topics"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(60), nullable=False)
    members = db.Column(db.String(500))                    # user ids "3,7"; empty = everyone


class ChatSession(db.Model):
    __tablename__ = "chat_sessions"
    id = db.Column(db.Integer, primary_key=True)
    topic_id = db.Column(db.Integer, index=True)
    title = db.Column(db.String(120), nullable=False)
    status = db.Column(db.String(8), default="open")       # open | closed
    decision = db.Column(db.String(300))
    by_id = db.Column(db.Integer)
    at = db.Column(db.DateTime, server_default=db.func.now())


class ChatMessage(db.Model):
    __tablename__ = "chat_messages"
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.Integer, index=True)
    user_id = db.Column(db.Integer)
    text = db.Column(db.String(1000), nullable=False)
    at = db.Column(db.DateTime, server_default=db.func.now())
    reply_to = db.Column(db.Integer)                       # quoted message id
    deleted = db.Column(db.Boolean, default=False)


class ChatRead(db.Model):
    """Last message a user has seen in a group (unread badge + blue ticks)."""
    __tablename__ = "chat_reads"
    user_id = db.Column(db.Integer, primary_key=True)
    topic_id = db.Column(db.Integer, primary_key=True)
    last_id = db.Column(db.Integer, default=0)


class ArrivalCheck(db.Model):
    """mohamad's decision on one arrival remark (key = order line id + remark kind)."""
    __tablename__ = "arrival_checks"
    key = db.Column(db.String(60), primary_key=True)
    state = db.Column(db.String(10))                      # saved | skipped
    at = db.Column(db.DateTime, server_default=db.func.now())


class SupplierNote(db.Model):
    """A note about a supplier / its rep (staff or admin write it)."""
    __tablename__ = "supplier_notes"
    id = db.Column(db.Integer, primary_key=True)
    agent_no = db.Column(db.String(20), index=True)
    kind = db.Column(db.String(30))
    text = db.Column(db.String(500), nullable=False)
    by = db.Column(db.String(120))
    by_id = db.Column(db.Integer)                  # who wrote it
    done = db.Column(db.Boolean, default=False)    # admin handled it (تمت)
    session_id = db.Column(db.Integer)             # discussion session the admin opened about it
    at = db.Column(db.DateTime, server_default=db.func.now())


class ShiftTask(db.Model):
    """Fixed task list per shift slot (opening, closing, fridge temperature...)."""
    __tablename__ = "shift_tasks"
    id = db.Column(db.Integer, primary_key=True)
    slot = db.Column(db.String(20), nullable=False)
    text = db.Column(db.String(160), nullable=False)


class TaskDone(db.Model):
    __tablename__ = "task_done"
    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, index=True)
    day = db.Column(db.Date, index=True)
    user_id = db.Column(db.Integer)
    at = db.Column(db.DateTime, server_default=db.func.now())
