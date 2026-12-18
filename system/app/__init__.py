import os
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager

db = SQLAlchemy()
login_manager = LoginManager()
login_manager.login_view = "main.login"


def create_app():
    app = Flask(__name__)

    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-change-me-in-prod")
    from datetime import timedelta
    app.config["REMEMBER_COOKIE_DURATION"] = timedelta(days=365)   # log in once per phone
    app.config["REMEMBER_COOKIE_SECURE"] = app.config["SESSION_COOKIE_SECURE"] = not app.debug and bool(os.environ.get("RENDER"))
    app.config["REMEMBER_COOKIE_SAMESITE"] = "Lax"

    # Database: Postgres in production (Render sets DATABASE_URL), SQLite locally.
    db_url = os.environ.get("DATABASE_URL", "sqlite:///h2o_system.db")
    if db_url.startswith("postgres://"):
        db_url = db_url.replace("postgres://", "postgresql://", 1)
    app.config["SQLALCHEMY_DATABASE_URI"] = db_url
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    if db_url.startswith("postgresql"):
        # a connection the server dropped (restart, idle) is tested and replaced
        # instead of failing the first screen after a deploy with an SSL error
        app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {"pool_pre_ping": True, "pool_recycle": 280}

    db.init_app(app)
    login_manager.init_app(app)

    from .routes import bp
    import json
    app.jinja_env.filters["fromjson"] = json.loads
    from .routes import note_kinds
    app.jinja_env.globals["note_kinds"] = note_kinds
    app.register_blueprint(bp)
    from . import perf, i18n
    perf.init(app)          # registered before i18n so it runs after it (zips the final page)
    i18n.init(app)
    from .staff import sbp
    app.register_blueprint(sbp)
    from .community import cbp
    app.register_blueprint(cbp)
    from .community import unread_total
    app.jinja_env.globals["chat_unread"] = unread_total
    from .msgs import text as wa_text
    app.jinja_env.globals["wa_text"] = wa_text
    from . import attach
    app.register_blueprint(attach.abp)
    app.jinja_env.globals["atts"] = attach.of

    with app.app_context():
        from . import models
        db.create_all()
        models.migrate()
        models.seed_if_empty()
        from . import matching
        matching.import_reference()
        from . import insurance
        insurance.import_old_paid()
        db.session.remove()
        db.engine.dispose()               # start serving with fresh connections, not the setup ones
    if os.environ.get("RENDER"):          # after a deploy/restart: fill the caches before the first person waits
        from .routes.sync import warm_later
        warm_later(app, wait=5)

    return app
