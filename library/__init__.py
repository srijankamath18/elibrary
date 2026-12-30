"""Flask application factory."""

from datetime import datetime
from pathlib import Path

from flask import Flask, render_template

from config import Config
from .extensions import csrf, db, login_manager


def create_app(config_class=Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Make sure generated QR/barcode images have a home.
    Path(app.config["GENERATED_DIR"]).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    from .blueprints.admin import admin
    from .blueprints.api import api
    from .blueprints.auth import auth
    from .blueprints.books import books
    from .blueprints.loans import loans

    app.register_blueprint(books)
    app.register_blueprint(auth)
    app.register_blueprint(loans)
    app.register_blueprint(admin)
    app.register_blueprint(api)

    # The JSON API authenticates with Bearer tokens / open read endpoints,
    # not browser session CSRF tokens.
    csrf.exempt(api)

    _register_error_pages(app)
    _register_template_helpers(app)
    _register_cli(app)

    return app


def _register_template_helpers(app: Flask) -> None:
    from .models import CopyStatus

    @app.template_filter("status_label")
    def status_label(status: str) -> str:
        return CopyStatus.label(status)

    @app.template_filter("dateonly")
    def dateonly(value) -> str:
        return value.strftime("%d %b %Y") if value else "-"

    @app.template_filter("datetimefmt")
    def datetimefmt(value) -> str:
        return value.strftime("%d %b %Y, %H:%M") if value else "-"

    @app.context_processor
    def inject_now():
        return {"now": datetime.utcnow(), "app_name": "E-Library"}


def _register_error_pages(app: Flask) -> None:
    @app.errorhandler(403)
    def forbidden(e):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("errors/404.html"), 404


def _register_cli(app: Flask) -> None:
    @app.cli.command("init-db")
    def init_db():
        """Create all tables."""
        db.create_all()
        print("Database tables created.")

    @app.cli.command("seed")
    def seed():
        """Load demo data (admin, members, books, loans, reservations)."""
        from .seed import seed_data

        seed_data()
        print("Demo data loaded.")

    @app.cli.command("reminders")
    def reminders():
        """Send due-soon / overdue e-mails."""
        from .services import send_due_reminders

        print(f"Sent {send_due_reminders()} reminder e-mail(s).")
