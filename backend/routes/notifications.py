"""Notification routes."""

from flask import Blueprint, g, jsonify

from errors import APIError
from extensions import db
from models import Notification
from services.auth_utils import require_auth
from services.serializers import serialize_notification

notifications_bp = Blueprint("notifications", __name__, url_prefix="/api/notifications")


@notifications_bp.get("")
@require_auth
def list_notifications():
    items = (
        Notification.query.filter_by(user_id=g.current_user.id)
        .order_by(Notification.created_at.desc())
        .limit(100)
        .all()
    )
    return jsonify([serialize_notification(n) for n in items]), 200


@notifications_bp.post("/<notification_id>/read")
@require_auth
def mark_notification_read(notification_id: str):
    notif = db.session.get(Notification, notification_id)
    if not notif or notif.user_id != g.current_user.id:
        raise APIError("not_found", "Notification not found.", 404)
    notif.read = True
    db.session.commit()
    return jsonify(serialize_notification(notif)), 200


@notifications_bp.post("/read-all")
@require_auth
def mark_all_read():
    Notification.query.filter_by(user_id=g.current_user.id, read=False).update(
        {"read": True}
    )
    db.session.commit()
    return jsonify({"ok": True}), 200
