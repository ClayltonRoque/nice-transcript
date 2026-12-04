"""Aplicação Flask do Nice Transcript."""

import os

from flask import Flask, jsonify
from werkzeug.exceptions import RequestEntityTooLarge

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
        from app.schema import upgrade_local_schema

        upgrade_local_schema()

    from app.routes.health import health_bp
    from app.routes.jobs import jobs_bp
    from app.routes.web import web_bp

    app.register_blueprint(health_bp)
    app.register_blueprint(jobs_bp)
    app.register_blueprint(web_bp)

    @app.errorhandler(RequestEntityTooLarge)
    
    def handle_request_too_large(_error):
        return jsonify(error={"message": "O arquivo ultrapassa o limite de tamanho permitido."}), 413

    return app
