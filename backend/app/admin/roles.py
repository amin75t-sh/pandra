#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Roles and data-sensitivity tiers for the admin panel.

`users.is_admin` answers "may this person open the panel at all". It deliberately
does NOT answer "may this person read a learner's chat transcript", and before
this module that was the same question: every staff member saw every row.

PRD §8.2 asks for the opposite — RBAC, least privilege and an audit trail on
access to raw chat and private files. So each view declares the *tier* of data it
exposes, each role declares the tiers it may read and write, and the panel
resolves the two on every request. Adding a view means picking its tier; adding a
role means listing tiers. Neither requires touching the other.

The tiers are about what a wrong grant would leak, not about which team owns the
feature:

  OPERATIONAL    aggregate//config rows that name no learner (plans, badges,
                 challenges, XP ledger rows are keyed by user id but carry no
                 content or contact detail)
  IDENTITY       who the learner is: phone, display name, login sessions, OTPs
  BILLING        money: subscriptions, payments, usage counters
  LEARNER_CONTENT  what the learner actually wrote or was shown — chat messages,
                 uploaded images, quiz answers. The tier this module exists for.
  PRIVATE_DOCS   the learner's own uploaded documents and their derived chunks.
                 Nothing is tagged with it yet; it is declared here so the
                 Private RAG plane (I-17) has a tier to land on instead of
                 arriving as an untagged view that everyone can read.
  CURRICULUM     official teaching material staff author and review — the final
                 exam bank. No learner data at all; written by OWNER and CONTENT,
                 the one role whose job it is.
"""
from enum import Enum


class Tier(str, Enum):
    OPERATIONAL = "operational"
    IDENTITY = "identity"
    BILLING = "billing"
    LEARNER_CONTENT = "learner_content"
    PRIVATE_DOCS = "private_docs"
    CURRICULUM = "curriculum"


class Role(str, Enum):
    OWNER = "owner"       # the whole panel, including handing out roles
    SUPPORT = "support"   # answers users: identity + billing, never chat content
    MARKETING = "marketing"  # campaigns: create/edit drafts; never activate
    CONTENT = "content"   # curriculum work: no learner data of any kind
    QUALITY = "quality"   # reads transcripts to judge answer quality; audited


# read_tiers / write_tiers per role. A tier absent from `read_tiers` makes every
# view at that tier inaccessible — hidden from the menu AND refused by URL.
#
# Two deliberate asymmetries:
#   * QUALITY reads LEARNER_CONTENT and PRIVATE_DOCS but not IDENTITY. Judging
#     whether an answer was grounded needs the transcript, never the phone number
#     behind it — that is what least privilege means here.
#   * Only OWNER and SUPPORT write anything, and neither writes LEARNER_CONTENT.
#     Nothing in the panel should be editing a learner's own words.
_MATRIX: dict[Role, tuple[frozenset[Tier], frozenset[Tier]]] = {
    Role.OWNER: (
        frozenset(Tier),
        frozenset({Tier.OPERATIONAL, Tier.IDENTITY, Tier.BILLING, Tier.CURRICULUM}),
    ),
    Role.SUPPORT: (
        frozenset({Tier.OPERATIONAL, Tier.IDENTITY, Tier.BILLING}),
        frozenset({Tier.IDENTITY, Tier.BILLING}),
    ),
    Role.CONTENT: (
        frozenset({Tier.OPERATIONAL, Tier.CURRICULUM}),
        frozenset({Tier.CURRICULUM}),
    ),
    Role.QUALITY: (
        frozenset({Tier.OPERATIONAL, Tier.LEARNER_CONTENT, Tier.PRIVATE_DOCS}),
        frozenset(),
    ),
    Role.MARKETING: (
        frozenset({Tier.OPERATIONAL}),
        frozenset({Tier.OPERATIONAL}),
    ),
}

# Tiers whose every read is worth a row in the audit log. A `quality` reviewer
# paging through 200 transcripts is exactly the access §8.2 wants recorded, and a
# mutation-only audit would record none of it.
AUDITED_READ_TIERS: frozenset[Tier] = frozenset({
    Tier.LEARNER_CONTENT, Tier.PRIVATE_DOCS})

ROLE_LABELS: dict[Role, str] = {
    Role.OWNER: "مالک",
    Role.SUPPORT: "پشتیبانی",
    Role.CONTENT: "محتوا",
    Role.QUALITY: "کیفیت",
    Role.MARKETING: "مارکتینگ",
}


def parse_role(raw: str | None) -> Role | None:
    """A stored `users.admin_role` string -> `Role`, or None if unset/unknown.

    An unknown value reads as None rather than raising: the column is free text
    that `_sync_missing_columns` added without a constraint, and a typo there
    must fail closed (no tiers) instead of 500-ing every admin request.
    """
    if not raw:
        return None
    try:
        return Role(str(raw).strip().lower())
    except ValueError:
        return None


def can_read(role: Role | None, tier: Tier) -> bool:
    if role is None:
        return False
    return tier in _MATRIX[role][0]


def can_write(role: Role | None, tier: Tier) -> bool:
    if role is None:
        return False
    return tier in _MATRIX[role][1]
