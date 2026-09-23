#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Grant or revoke staff access to the admin panel.

The panel needs two facts that never travel together: the shared password from
`ADMIN_PANEL_PASSWORD`, and `users.is_admin` on a real row. This sets the second.
The user must already exist — sign in once through the normal phone/OTP flow
first, so the identity stays a verified phone number rather than a row typed by
an operator.

`is_admin` only opens the door; what someone sees inside is their `--role`
(backend/app/admin/roles.py). A grant without a role is a staff account that can
log in and read nothing, which is the safe direction to fail but almost never
what the operator meant — so this script requires the role explicitly.

Run from the PROJECT ROOT, against the same DATABASE_URL the API uses:

    python -m backend.scripts.grant_admin 09121112233 --role support
    python -m backend.scripts.grant_admin 09121112233 --role quality
    python -m backend.scripts.grant_admin 09121112233 --revoke
    python -m backend.scripts.grant_admin --list
"""
from __future__ import annotations

import argparse
import sys

from sqlalchemy import select

from backend.app.admin.roles import ROLE_LABELS, Role
from backend.app.database import SessionLocal, init_db
from backend.app.models.auth import User
from backend.app.utils.phone import normalize_phone


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("phone", nargs="?", help="mobile number in any common format")
    ap.add_argument("--revoke", action="store_true", help="remove staff access")
    ap.add_argument("--role", choices=[r.value for r in Role],
                    help="which slice of the panel this person may see: "
                         + ", ".join(f"{r.value} ({ROLE_LABELS[r]})" for r in Role))
    ap.add_argument("--list", action="store_true", dest="list_admins",
                    help="list the current admins and exit")
    args = ap.parse_args(argv)

    init_db()          # also adds the is_admin column to a pre-existing database
    db = SessionLocal()
    try:
        if args.list_admins:
            admins = db.execute(
                select(User).where(User.is_admin.is_(True))).scalars().all()
            if not admins:
                print("no admins")
            for u in admins:
                print(f"{u.phone}\t{u.admin_role or 'NO ROLE'}"
                      f"\t{u.display_name or '-'}\t{u.id}")
            return 0

        if not args.phone:
            ap.error("a phone number is required (or use --list)")
        if not args.revoke and not args.role:
            ap.error("--role is required when granting (see --help for the list)")

        phone = normalize_phone(args.phone)
        user = db.execute(
            select(User).where(User.phone == phone)).scalar_one_or_none()
        if user is None:
            print(f"no user with phone {phone} — sign in through the app once first",
                  file=sys.stderr)
            return 1

        user.is_admin = not args.revoke
        # Clearing the role on revoke matters: without it, re-granting later
        # would silently restore whatever access this person had before.
        user.admin_role = None if args.revoke else args.role
        db.commit()
        print(f"{phone}: is_admin={user.is_admin} role={user.admin_role or '-'}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
