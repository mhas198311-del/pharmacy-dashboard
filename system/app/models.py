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


class SyncLog(db.Model):
    """Audit trail of every sync push (mohamad's protection: a visible log)."""
    __tablename__ = "sync_log"
    id = db.Column(db.Integer, primary_key=True)
    at = db.Column(db.DateTime, server_default=db.func.now())
    source_table = db.Column(db.String(64))
    rows = db.Column(db.Integer)
    note = db.Column(db.String(255))


class MatchLink(db.Model):
    """A confirmed link from a supplier's raw item name to one of our Galaxy
    items (or a decision to ignore it). Saved forever, so the next supplier
    list recognises the same name on its own."""
    __tablename__ = "match_links"
    id = db.Column(db.Integer, primary_key=True)
    supplier = db.Column(db.String(120), default="")      # supplier/warehouse the name came from
    raw_name = db.Column(db.String(255), nullable=False)   # the supplier's own text
    medicine_no = db.Column(db.String(32))                 # our MEDICINE_CARD item (null if ignored)
    status = db.Column(db.String(16), default="linked")    # linked | ignored
    at = db.Column(db.DateTime, server_default=db.func.now())
    by = db.Column(db.String(120))
    __table_args__ = (db.UniqueConstraint("supplier", "raw_name",
                                          name="uq_match_supplier_name"),)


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


class Setting(db.Model):
    """Small key/value settings (e.g. current bank balance)."""
    __tablename__ = "settings"
    key = db.Column(db.String(64), primary_key=True)
    value = db.Column(db.String(255))


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


def seed_if_empty():
    """Seed demo users so the prototype is usable. Real staff come from Settings later."""
    if User.query.first():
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
