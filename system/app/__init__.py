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

    # Database: Postgres in production (Render sets DATABASE_URL), SQLite locally.
    db_url = os.environ.get("DATABASE_URL", "sqlite:///h2o_system.db")
    if db_url.startswith("postgres://"):
        db_url = db_url.replace("postgres://", "postgresql://", 1)
    app.config["SQLALCHEMY_DATABASE_URI"] = db_url
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    db.init_app(app)
    login_manager.init_app(app)

    from .routes import bp
    app.register_blueprint(bp)
    from .staff import sbp
    app.register_blueprint(sbp)
    from .community import cbp
    app.register_blueprint(cbp)

    with app.app_context():
        from . import models
        db.create_all()
        models.migrate()
        models.seed_if_empty()
        from . import matching
        matching.import_reference()
        from . import insurance
        insurance.import_old_paid()

    return app
