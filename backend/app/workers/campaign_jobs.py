#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RQ delivery entrypoint for one campaign delivery.

Claims the row atomically (`queued -> sending`), then lets the service re-check
campaign status/version, exit/goal state, opt-out, consent and frequency rules
right before delivery. A paused campaign or replaced version has no effect.
"""
import logging

from backend.app.database import SessionLocal
from backend.app.services.marketing import campaign_service

log = logging.getLogger("campaigns")

WORKER_PATH = campaign_service.CAMPAIGN_WORKER_PATH


def deliver_campaign_delivery(delivery_id: str) -> None:
    db = SessionLocal()
    try:
        campaign_service.deliver_delivery(db, delivery_id)
    finally:
        db.close()
