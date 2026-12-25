"""SQLAlchemy database models for RoomSplit.

All monetary values are stored strictly as INTEGER paise (never floats).
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, Index, UniqueConstraint

from extensions import db


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.String(32), primary_key=True, default=lambda: new_id("usr"))
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(254), nullable=False, unique=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    currency = db.Column(db.String(3), nullable=False, default="INR")
    notify_new_expense = db.Column(db.Boolean, nullable=False, default=True)
    notify_settlement = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    groups_created = db.relationship("Group", back_populates="creator", lazy="dynamic")
    memberships = db.relationship("GroupMember", back_populates="user", lazy="dynamic")
    notifications = db.relationship(
        "Notification",
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )


class Group(db.Model):
    __tablename__ = "groups"

    id = db.Column(db.String(32), primary_key=True, default=lambda: new_id("grp"))
    name = db.Column(db.String(120), nullable=False)
    category = db.Column(db.String(32), nullable=False, default="other")
    description = db.Column(db.String(500), nullable=False, default="")
    created_by = db.Column(
        db.String(32), db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    creator = db.relationship("User", back_populates="groups_created")
    members = db.relationship(
        "GroupMember",
        back_populates="group",
        cascade="all, delete-orphan",
        order_by="GroupMember.id",
    )
    expenses = db.relationship(
        "Expense",
        back_populates="group",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )
    settlements = db.relationship(
        "Settlement",
        back_populates="group",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )


class GroupMember(db.Model):
    __tablename__ = "group_members"

    id = db.Column(db.String(32), primary_key=True, default=lambda: new_id("mem"))
    group_id = db.Column(
        db.String(32), db.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id = db.Column(
        db.String(32), db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    display_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(254), nullable=False, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    removed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("group_id", "email", name="uq_group_member_email"),
    )

    group = db.relationship("Group", back_populates="members")
    user = db.relationship("User", back_populates="memberships")


class Expense(db.Model):
    __tablename__ = "expenses"

    id = db.Column(db.String(32), primary_key=True, default=lambda: new_id("exp"))
    group_id = db.Column(
        db.String(32), db.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title = db.Column(db.String(160), nullable=False)
    description = db.Column(db.String(500), nullable=False, default="")
    amount_paise = db.Column(db.Integer, nullable=False)
    paid_by_member_id = db.Column(
        db.String(32),
        db.ForeignKey("group_members.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    category = db.Column(db.String(32), nullable=False, default="other")
    date = db.Column(db.String(10), nullable=False)  # YYYY-MM-DD
    split_method = db.Column(db.String(16), nullable=False)  # equal | exact | percentage
    created_by = db.Column(
        db.String(32), db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="ck_expense_amount_positive"),
        CheckConstraint(
            "split_method IN ('equal', 'exact', 'percentage')",
            name="ck_expense_split_method",
        ),
        Index("ix_expenses_group_date", "group_id", "date"),
    )

    group = db.relationship("Group", back_populates="expenses")
    payer = db.relationship("GroupMember", foreign_keys=[paid_by_member_id])
    creator = db.relationship("User", foreign_keys=[created_by])
    splits = db.relationship(
        "ExpenseSplit",
        back_populates="expense",
        cascade="all, delete-orphan",
    )


class ExpenseSplit(db.Model):
    __tablename__ = "expense_splits"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    expense_id = db.Column(
        db.String(32), db.ForeignKey("expenses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    member_id = db.Column(
        db.String(32),
        db.ForeignKey("group_members.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    share_paise = db.Column(db.Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint("expense_id", "member_id", name="uq_expense_split_member"),
        CheckConstraint("share_paise >= 0", name="ck_expense_split_non_negative"),
    )

    expense = db.relationship("Expense", back_populates="splits")
    member = db.relationship("GroupMember", foreign_keys=[member_id])


class Settlement(db.Model):
    __tablename__ = "settlements"

    id = db.Column(db.String(32), primary_key=True, default=lambda: new_id("stl"))
    group_id = db.Column(
        db.String(32), db.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True
    )
    from_member_id = db.Column(
        db.String(32),
        db.ForeignKey("group_members.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    to_member_id = db.Column(
        db.String(32),
        db.ForeignKey("group_members.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    amount_paise = db.Column(db.Integer, nullable=False)
    date = db.Column(db.String(10), nullable=False)  # YYYY-MM-DD
    created_by = db.Column(
        db.String(32), db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="ck_settlement_amount_positive"),
        CheckConstraint("from_member_id <> to_member_id", name="ck_settlement_distinct_members"),
        Index("ix_settlements_group_date", "group_id", "date"),
    )

    group = db.relationship("Group", back_populates="settlements")
    from_member = db.relationship("GroupMember", foreign_keys=[from_member_id])
    to_member = db.relationship("GroupMember", foreign_keys=[to_member_id])
    creator = db.relationship("User", foreign_keys=[created_by])


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.String(32), primary_key=True, default=lambda: new_id("ntf"))
    user_id = db.Column(
        db.String(32), db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    type = db.Column(db.String(32), nullable=False, default="system")
    message = db.Column(db.String(500), nullable=False)
    read = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    user = db.relationship("User", back_populates="notifications")


class PasswordResetToken(db.Model):
    __tablename__ = "password_reset_tokens"

    id = db.Column(db.String(32), primary_key=True, default=lambda: new_id("rst"))
    user_id = db.Column(
        db.String(32), db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash = db.Column(db.String(64), nullable=False, unique=True, index=True)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    used_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    user = db.relationship("User")
