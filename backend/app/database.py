#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLAlchemy 2.x engine/session. SQLite for local dev, PostgreSQL via DATABASE_URL."""
import logging
import os
import re
from sqlalchemy import (create_engine, inspect as sa_inspect, or_ as sa_or,
                        text as sa_text, update as sa_update)
from sqlalchemy.orm import DeclarativeBase, sessionmaker, Session
from backend.app.config import settings

log = logging.getLogger("database")

_connect_args = {"check_same_thread": False} if settings.DATABASE_URL.startswith("sqlite") else {}

# for a file-based sqlite URL, make sure the parent directory exists
if settings.DATABASE_URL.startswith("sqlite") and ":memory:" not in settings.DATABASE_URL:
    _db_path = settings.DATABASE_URL.split("sqlite:///", 1)[-1]
    _parent = os.path.dirname(os.path.abspath(_db_path))
    os.makedirs(_parent, exist_ok=True)

engine = create_engine(settings.DATABASE_URL, connect_args=_connect_args, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

class Base(DeclarativeBase):
    pass

def _sync_missing_columns(bind) -> None:
    """Additive self-heal for a schema-less (no-Alembic) project.

    `create_all()` creates missing *tables* but never alters *existing* ones, so
    adding a column to a model silently diverges from any pre-existing DB and
    inserts then fail at runtime (e.g. "table tutor_messages has no column named
    roadmap_suggestion"). This walks every model table already on disk and issues
    `ALTER TABLE ADD COLUMN` for any column the model has but the table lacks.

    Strictly additive & nullable: it never drops, retypes, or adds NOT NULL (the
    emitted DDL carries only the type, so the column is nullable — safe to add to
    a populated table on both SQLite and PostgreSQL). Idempotent no-op once in sync.
    """
    insp = sa_inspect(bind)
    existing_tables = set(insp.get_table_names())
    with bind.begin() as conn:
        for table in Base.metadata.tables.values():
            if table.name not in existing_tables:
                continue  # brand-new table — create_all() already built it in full
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                coltype = col.type.compile(dialect=bind.dialect)
                conn.execute(sa_text(
                    f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {coltype}'))
                log.warning("init_db: added missing column %s.%s (%s)",
                            table.name, col.name, coltype)


_LEGACY_TUTOR_UNIQUE = "uq_tutor_session_user_subject"

# Column list of the post-multichat tutor_sessions table, named explicitly.
# `INSERT ... SELECT *` would silently corrupt data the moment the model's
# column order diverges from the old table's.
_TUTOR_SESSION_COLUMNS = (
    "id", "user_id", "subject", "subject_en", "title",
    "final_exam_attempt_id", "final_exam_question_id", "primary_scope",
    "created_at", "updated_at")


def _drop_legacy_tutor_session_unique(bind) -> None:
    """Remove the one-chat-per-subject UNIQUE constraint from an existing DB.

    Multi-chat means many conversations per (user, subject). `create_all()`
    never alters an existing table, so a DB created before this change keeps
    the constraint and the second chat of a subject dies with an IntegrityError.

    SQLite can't DROP a constraint: a *named* UniqueConstraint is emitted inline
    in CREATE TABLE, so it isn't even visible to `PRAGMA index_list` (which shows
    only `sqlite_autoindex_*`). The only route is a table rebuild. Idempotent:
    it reads the stored DDL from sqlite_master and returns when the constraint
    is already gone. On PostgreSQL a plain DROP CONSTRAINT IF EXISTS does it.
    """
    insp = sa_inspect(bind)
    if "tutor_sessions" not in set(insp.get_table_names()):
        return  # fresh DB — create_all() already built it without the constraint

    if bind.dialect.name != "sqlite":
        with bind.begin() as conn:
            conn.execute(sa_text(
                f'ALTER TABLE tutor_sessions DROP CONSTRAINT IF EXISTS "{_LEGACY_TUTOR_UNIQUE}"'))
        return

    with bind.begin() as conn:
        ddl = conn.execute(sa_text(
            "SELECT sql FROM sqlite_master WHERE type='table' "
            "AND name='tutor_sessions'")).scalar() or ""
        if _LEGACY_TUTOR_UNIQUE not in ddl:
            return  # already migrated

    cols = ", ".join(f'"{c}"' for c in _TUTOR_SESSION_COLUMNS)
    # foreign_keys can't be toggled inside a transaction, hence the separate
    # connection scopes. This app never turns FKs on, but the rebuild must not
    # depend on that being true forever.
    with bind.connect() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conn.exec_driver_sql("BEGIN")
        try:
            conn.exec_driver_sql(
                'CREATE TABLE "tutor_sessions_new" ('
                ' "id" VARCHAR(36) NOT NULL PRIMARY KEY,'
                ' "user_id" VARCHAR(36),'
                ' "subject" VARCHAR(80),'
                ' "subject_en" VARCHAR(40),'
                ' "title" VARCHAR(120),'
                ' "final_exam_attempt_id" VARCHAR(36),'
                ' "final_exam_question_id" VARCHAR(36),'
                ' "primary_scope" JSON,'
                ' "created_at" DATETIME,'
                ' "updated_at" DATETIME)')
            conn.exec_driver_sql(
                f'INSERT INTO "tutor_sessions_new" ({cols}) '
                f'SELECT {cols} FROM "tutor_sessions"')
            conn.exec_driver_sql('DROP TABLE "tutor_sessions"')
            conn.exec_driver_sql(
                'ALTER TABLE "tutor_sessions_new" RENAME TO "tutor_sessions"')
            conn.exec_driver_sql(
                'CREATE INDEX IF NOT EXISTS "ix_tutor_sessions_user_id" '
                'ON "tutor_sessions" ("user_id")')
            conn.exec_driver_sql("PRAGMA foreign_key_check")
            conn.exec_driver_sql("COMMIT")
        except Exception:
            conn.exec_driver_sql("ROLLBACK")
            raise
        finally:
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
    log.warning("init_db: rebuilt tutor_sessions to drop %s", _LEGACY_TUTOR_UNIQUE)


def _relax_payment_plan_id(bind) -> None:
    """Drop NOT NULL from `payments.plan_id`, once.

    A bamboo purchase is a Payment with `credit_pack_id` and no plan. A table
    created before that carries `plan_id NOT NULL`, which `_sync_missing_columns`
    (additive only) cannot change. PostgreSQL: one ALTER. SQLite cannot alter a
    column, so the table is rebuilt from its own stored DDL with only that
    constraint removed — every other column, both unique constraints and the
    indexes come back exactly as they were. Idempotent: returns when the column
    is already nullable (a fresh database, or a second boot).
    """
    insp = sa_inspect(bind)
    if "payments" not in set(insp.get_table_names()):
        return
    col = next((c for c in insp.get_columns("payments") if c["name"] == "plan_id"), None)
    if col is None or col["nullable"]:
        return

    if bind.dialect.name != "sqlite":
        with bind.begin() as conn:
            conn.execute(sa_text("ALTER TABLE payments ALTER COLUMN plan_id DROP NOT NULL"))
        log.warning("init_db: dropped NOT NULL from payments.plan_id")
        return

    with bind.connect() as conn:
        ddl = conn.execute(sa_text(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='payments'")).scalar()
        index_ddl = [row[0] for row in conn.execute(sa_text(
            "SELECT sql FROM sqlite_master WHERE type='index' "
            "AND tbl_name='payments' AND sql IS NOT NULL"))]
    new_ddl, relaxed = re.subn(r"(\bplan_id\s+VARCHAR\(36\))\s+NOT NULL", r"\1", ddl, count=1)
    new_ddl, renamed = re.subn(r'^CREATE TABLE\s+"?payments"?', 'CREATE TABLE "payments_new"',
                               new_ddl, count=1)
    if relaxed != 1 or renamed != 1:
        raise RuntimeError("init_db: payments DDL has an unexpected shape; "
                           "relax payments.plan_id by hand")
    cols = ", ".join(f'"{c["name"]}"' for c in insp.get_columns("payments"))
    # Same transaction dance as `_drop_legacy_tutor_session_unique`.
    with bind.connect() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conn.exec_driver_sql("BEGIN")
        try:
            conn.exec_driver_sql(new_ddl)
            conn.exec_driver_sql(
                f'INSERT INTO "payments_new" ({cols}) SELECT {cols} FROM "payments"')
            conn.exec_driver_sql('DROP TABLE "payments"')
            conn.exec_driver_sql('ALTER TABLE "payments_new" RENAME TO "payments"')
            for sql in index_ddl:
                conn.exec_driver_sql(sql)
            conn.exec_driver_sql("PRAGMA foreign_key_check")
            conn.exec_driver_sql("COMMIT")
        except Exception:
            conn.exec_driver_sql("ROLLBACK")
            raise
        finally:
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
    log.warning("init_db: rebuilt payments to drop NOT NULL from plan_id")



def _ensure_winback_indexes(bind) -> None:
    """create_all adds indexes only to new tables. `users` predates
    `last_learning_at`, so its index is added explicitly; both SQLite and
    PostgreSQL support IF NOT EXISTS."""
    with bind.begin() as conn:
        conn.execute(sa_text(
            "CREATE INDEX IF NOT EXISTS ix_users_last_learning_at "
            "ON users (last_learning_at)"))
        conn.execute(sa_text(
            "CREATE INDEX IF NOT EXISTS ix_marketing_sends_created_at "
            "ON marketing_sends (created_at)"))
        conn.execute(sa_text(
            "CREATE INDEX IF NOT EXISTS ix_tutor_sessions_created_at "
            "ON tutor_sessions (created_at)"))
        conn.execute(sa_text(
            "CREATE INDEX IF NOT EXISTS ix_final_exam_attempts_started_at "
            "ON final_exam_attempts (started_at)"))


def init_db() -> None:
    """Create tables, then additively sync any columns added to models since the
    DB was first created. (Project has no Alembic; create_all is the dev pattern.)"""
    import backend.app.models.roadmaps  # noqa: F401  ensure models are registered
    import backend.app.models.auth      # noqa: F401  users / otp codes / auth tokens
    import backend.app.models.tutor     # noqa: F401  tutor sessions / messages
    import backend.app.models.notification  # noqa: F401  notifications
    import backend.app.models.progress  # noqa: F401  user_progress / xp_events / badges
    import backend.app.models.account   # noqa: F401  settings / focus sessions / quiz results
    import backend.app.models.adaptive_learning  # noqa: F401  adaptive learning sessions
    import backend.app.models.daily_challenge  # noqa: F401  daily_challenges
    import backend.app.models.tutor_attachment  # noqa: F401  tutor image attachments
    import backend.app.models.tutor_voice  # noqa: F401  tutor voice attachments
    import backend.app.models.tutor_turn  # noqa: F401  idempotent turn receipts
    import backend.app.models.billing  # noqa: F401  plans / subscriptions / payments / usage
    import backend.app.models.admin_audit  # noqa: F401  staff audit trail
    import backend.app.models.push  # noqa: F401  devices / push messages
    import backend.app.models.app_release  # noqa: F401  frontend releases
    import backend.app.models.final_exam  # noqa: F401  final exam bank
    import backend.app.models.referral  # noqa: F401  referral codes / referrals
    import backend.app.models.marketing  # noqa: F401  win-back flows / sends / events
    import backend.app.models.analytics  # noqa: F401  activation events / feedback
    import backend.app.models.campaigns  # noqa: F401  campaign engine tables
    import backend.app.models.grade_interest  # noqa: F401  unavailable-grade interest
    Base.metadata.create_all(bind=engine)
    _sync_missing_columns(engine)
    _ensure_winback_indexes(engine)
    _relax_payment_plan_id(engine)
    _drop_legacy_tutor_session_unique(engine)
    _backfill_admin_roles(engine)
    _seed_free_plan()
    _seed_marketing_flows()
    _migrate_bamboo_lots()


def _backfill_admin_roles(bind) -> None:
    """Give admins that predate `users.admin_role` the `owner` role, once.

    Without this, deploying RBAC locks every existing staff member out of the
    panel, because an unset role resolves to no tiers. Backfilling to `owner`
    keeps their access exactly as it was the day before — the migration changes
    what the system *can* express, not what anyone currently holds.

    It only ever fills NULLs, so demoting an owner later sticks: the next boot
    sees a non-NULL value and leaves it alone.
    """
    from backend.app.models.auth import User
    # Built as a Core expression rather than raw SQL: `is_admin = 1` is valid on
    # SQLite and a type error on PostgreSQL, where the column is a real boolean.
    stmt = (sa_update(User)
            .where(User.is_admin.is_(True))
            .where(sa_or(User.admin_role.is_(None), User.admin_role == ""))
            .values(admin_role="owner"))
    with bind.begin() as conn:
        result = conn.execute(stmt)
        if result.rowcount:
            log.warning("init_db: backfilled admin_role='owner' for %s pre-RBAC admin(s)",
                        result.rowcount)


def _seed_free_plan() -> None:
    """The free plan must exist before the first request reads entitlement."""
    from backend.app.services.billing.seed import seed_free_plan
    db = SessionLocal()
    try:
        seed_free_plan(db)
    finally:
        db.close()

def _seed_marketing_flows() -> None:
    """Win-back flows ship `off`; this only creates missing rows, never edits."""
    from backend.app.services.marketing.seed import seed_marketing_flows
    db = SessionLocal()
    try:
        actions = seed_marketing_flows(db)
        if actions:
            log.warning("init_db: %s", "; ".join(actions))
    finally:
        db.close()


def _migrate_bamboo_lots() -> None:
    """Move pre-lots `credit_balances` into `legacy` lots, once per user."""
    from backend.app.services.billing.credit_service import migrate_legacy_balances
    db = SessionLocal()
    try:
        migrated = migrate_legacy_balances(db)
        if migrated:
            log.warning("init_db: migrated %s bamboo balance(s) into legacy lots", migrated)
    finally:
        db.close()


def get_db() -> Session:
    """FastAPI dependency yielding a session and always closing it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
