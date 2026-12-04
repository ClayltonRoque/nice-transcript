"""Aplicação Flask do Nice Transcript."""

import os

from flask import Flask

from app.config import Config
from app.extensions import db


def create_app(config_class: type[Config] = Config) -> Flask:
    """Cria e configura a aplicação Flask."""
    app = Flask(__name__)
    app.config.from_object(config_class)
    os.makedirs(app.instance_path, exist_ok=True)
    db.init_app(app)

    from app import models  # noqa: F401 - registra os modelos no metadata do SQLAlchemy.

    with app.app_context():
        db.create_all()

    from app.routes.health import health_bp

    app.register_blueprint(health_bp)
    return app
