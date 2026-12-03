"""Endpoint de saúde da API."""

from flask import Blueprint, jsonify


health_bp = Blueprint("health", __name__)


@health_bp.get("/health")
def health():
    """Indica que o processo Flask está respondendo."""
    return jsonify(status="ok"), 200
