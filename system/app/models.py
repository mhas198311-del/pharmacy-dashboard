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
