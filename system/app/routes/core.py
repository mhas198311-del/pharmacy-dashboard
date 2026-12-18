"""Login, launcher, home, the app's service worker."""
from .base import *  # noqa: F401,F403  (bp, db, flask helpers, models used everywhere)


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
    staff -> staff app; admin -> phone home (cards, 18-12) on a phone, PC home otherwise.
    The page with all screens stays at /app."""
    if current_user.role != "admin":
        return redirect(url_for("main.screen", name="Staff"))
    phone = "Mobi" in (request.headers.get("User-Agent") or "")
    return redirect(url_for("main.screen", name="AdminHome" if phone else "Main"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.home"))
    error = None
    if request.method == "POST":
        ar = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")   # Arabic-keyboard digits
        phone = (request.form.get("phone") or "").strip().translate(ar).replace(" ", "")
        pw = request.form.get("password") or ""
        user = User.query.filter_by(phone=phone).first()
        if user and user.active is not False and (user.check_password(pw) or user.check_password(pw.translate(ar))):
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
