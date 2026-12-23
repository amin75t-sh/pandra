#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The win-back dashboard: counts, a run button, a global stop, and a test send.

Kept out of `views.py` because it is a page, not a model view. It still lives
inside the admin panel and therefore inherits the same session cookie and role
check; `is_accessible` is the only gate and it fails closed.
"""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse
from starlette_admin import CustomView, route

from backend.app.admin.roles import Tier, can_read
from backend.app.config import settings
from backend.app.database import SessionLocal
from backend.app.models.marketing import MarketingFlow, MarketingSend, MarketingStep
from backend.app.models.notification import Notification
from backend.app.services.generation_queue import build_rq_queue
from backend.app.services.marketing.segments import eligible_user_ids
from backend.app.services.marketing.winback_service import WinbackService, report
from backend.app.services.push.push_service import PushService


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None


def dashboard_data(db: Session) -> dict:
    stats = report(db, days=7)
    now = _now()
    rows = []
    for flow in (db.query(MarketingFlow)
                 .order_by(MarketingFlow.priority, MarketingFlow.key)):
        step = (db.query(MarketingStep)
                .filter_by(flow_id=flow.id)
                .order_by(MarketingStep.step_index).first())
        eligible = (eligible_user_ids(db, flow.key, step.step_index,
                                      step.delay_days, now) if step else [])
        row = dict(stats["flows"].get(flow.key, {}))
        row.update({
            "key": flow.key, "title_fa": flow.title_fa, "mode": flow.mode,
            "priority": flow.priority,
            "holdout_percent": flow.holdout_percent,
            "rollout_percent": flow.rollout_percent,
            "live_since": _iso(flow.live_since),
            "paused_reason": flow.paused_reason,
            "eligible_now": len(eligible),
            "preview_user_ids": eligible[:5],
        })
        rows.append(row)
    last = db.query(func.max(MarketingSend.sent_at)).scalar()
    return {"last_send_at": _iso(last), "flows": rows}


def pause_all_flows(db: Session) -> int:
    flows = db.query(MarketingFlow).all()
    for flow in flows:
        flow.mode = "off"
        flow.live_since = None
        flow.paused_reason = "توقف دستی از داشبورد"
    try:
        from backend.app.services.marketing.campaign_service import pause_all_campaigns
        pause_all_campaigns(db, "admin", reason="توقف دستی از داشبورد")
    except Exception:  # noqa: BLE001 - campaign tables may be absent on old DBs
        log.exception("winback: global stop could not pause campaigns")
    db.commit()
    return len(flows)


def send_test(db: Session, admin_user_id: str) -> Notification:
    flow = db.query(MarketingFlow).filter_by(key="lapsed").one_or_none()
    step = (db.query(MarketingStep).filter_by(flow_id=flow.id)
            .order_by(MarketingStep.step_index).first() if flow else None)
    title = step.inbox_title if step else "پیام آزمایشی بازگشت کاربر"
    body = step.inbox_body if step else "این یک پیام آزمایشی از داشبورد است."
    path = step.path if step else "/app/home"
    note = Notification(user_id=admin_user_id, type="winback_test", title=title,
                        payload={"body": body, "path": path, "test": True})
    db.add(note)
    db.commit()
    db.refresh(note)
    PushService(db).send_to_user(
        admin_user_id,
        title=step.push_title if step else "تست بازگشت کاربر",
        body=step.push_body if step else body, path=path)
    return note


def _session(request: Request) -> tuple[Session, bool]:
    """The panel's request-scoped session, or one we own and must close."""
    session = getattr(request.state, "session", None)
    if session is not None:
        return session, False
    return SessionLocal(), True


_PAGE = r"""<!doctype html>
<html lang="fa" dir="rtl"><head><meta charset="utf-8">
<title>داشبورد بازگشت کاربر</title>
<style>
 body{font-family:Vazirmatn,Tahoma,sans-serif;background:#f7f7f5;margin:0;padding:24px;color:#1f2937}
 h1{font-size:20px;margin:0 0 4px}
 .muted{color:#6b7280;font-size:13px;margin-bottom:18px}
 table{width:100%;border-collapse:collapse;background:#fff;border-radius:12px;overflow:hidden;
       box-shadow:0 1px 3px rgba(0,0,0,.08)}
 th,td{padding:10px 12px;font-size:13px;text-align:right;border-bottom:1px solid #eee}
 th{background:#fafafa;font-weight:700}
 .pill{display:inline-block;padding:2px 8px;border-radius:99px;font-size:11px}
 .off{background:#e5e7eb}.dry{background:#fef3c7}.live{background:#dcfce7}
 .bar{display:flex;gap:8px;margin:16px 0;flex-wrap:wrap}
 button{border:0;border-radius:10px;padding:9px 14px;font-family:inherit;font-size:13px;
        cursor:pointer;background:#111827;color:#fff}
 button.ghost{background:#fff;color:#111827;box-shadow:inset 0 0 0 1px #d1d5db}
 #out{font-size:12px;color:#374151;margin-top:12px;white-space:pre-wrap}
</style></head><body>
<h1>داشبورد بازگشت کاربر</h1>
<div class="muted" id="meta">در حال بارگذاری…</div>
<div class="bar">
 <button onclick="act('run')">اجرای فوری تیک</button>
 <button class="ghost" onclick="act('test-send')">ارسال آزمایشی به من</button>
 <button class="ghost" onclick="act('pause-all')">توقف سراسری</button>
</div>
<table><thead><tr>
 <th>فلو</th><th>وضعیت</th><th>واجد شرایط</th><th>ارسال (۷ روز)</th>
 <th>کنترل</th><th>بازگشت ارسال</th><th>بازگشت کنترل</th><th>uplift</th>
 <th>هزینه/بازگشت</th>
</tr></thead><tbody id="rows"></tbody></table>
<div id="out"></div>
<script>
const BASE = location.pathname.replace(/\/+$/, '');
const csrf = () => decodeURIComponent(
  (document.cookie.match(/(?:^|;\s*)starlette_admin_csrftoken=([^;]+)/) || [,''])[1]);
const esc = (v) => String(v ?? '—').replace(/[&<>"']/g,
  c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function load(){
  const r = await fetch(BASE + '/data', {credentials:'same-origin'});
  const data = await r.json();
  document.getElementById('meta').textContent =
    'آخرین ارسال: ' + esc(data.last_send_at);
  document.getElementById('rows').innerHTML = data.flows.map(f => `
    <tr>
      <td>${esc(f.title_fa)}<br><span class="muted">${esc(f.key)}</span></td>
      <td><span class="pill ${f.mode==='live'?'live':f.mode==='dry_run'?'dry':'off'}">${esc(f.mode)}</span>
        ${f.paused_reason ? '<br><span class="muted">'+esc(f.paused_reason)+'</span>' : ''}</td>
      <td>${esc(f.eligible_now)}</td>
      <td>${esc(f.sent)}</td>
      <td>${esc(f.holdout)}</td>
      <td>${esc(f.returned_sent)}</td>
      <td>${esc(f.returned_holdout)}</td>
      <td>${(f.uplift*100).toFixed(1)}٪</td>
      <td>${esc(f.cost_per_return)}</td>
    </tr>`).join('');
}
async function act(name){
  const r = await fetch(BASE + '/' + name, {method:'POST', credentials:'same-origin',
    headers:{'X-CSRFToken': csrf()}});
  const body = await r.text();
  document.getElementById('out').textContent = name + ': ' + body;
  load();
}
load();
</script></body></html>"""


class WinbackDashboardView(CustomView):
    menu_label = "بازگشت کاربر"
    icon = "fa fa-rotate-left"
    path = "/winback"
    tier = Tier.IDENTITY

    def is_accessible(self, request: Request) -> bool:
        role = getattr(getattr(request, "state", None), "admin_role", None)
        return can_read(role, self.tier)

    @route("")
    async def index(self, request: Request):
        return HTMLResponse(_PAGE)

    @route("/data", methods=["GET"])
    async def data(self, request: Request):
        return await run_in_threadpool(_load_data, request)

    @route("/run", methods=["POST"])
    async def run(self, request: Request):
        return await run_in_threadpool(_run_tick, request)

    @route("/pause-all", methods=["POST"])
    async def pause_all(self, request: Request):
        return await run_in_threadpool(_pause_all, request)

    @route("/test-send", methods=["POST"])
    async def test_send(self, request: Request):
        return await run_in_threadpool(_send_test, request)


# Sync bodies: the dashboard's queries, the whole tick and per-device FCM are
# blocking, so they run in Starlette's threadpool instead of the event loop.
def _load_data(request: Request) -> JSONResponse:
    db, own = _session(request)
    try:
        return JSONResponse(dashboard_data(db))
    finally:
        if own:
            db.close()


def _run_tick(request: Request) -> JSONResponse:
    db, own = _session(request)
    try:
        queue = build_rq_queue(settings.NOTIFICATION_QUEUE_NAME)
        return JSONResponse(WinbackService(db, queue).tick())
    finally:
        if own:
            db.close()


def _pause_all(request: Request) -> JSONResponse:
    db, own = _session(request)
    try:
        return JSONResponse({"paused": pause_all_flows(db)})
    finally:
        if own:
            db.close()


def _send_test(request: Request) -> JSONResponse:
    admin_user_id = getattr(request.state, "admin_user_id", None)
    if not admin_user_id:
        return JSONResponse({"error": "no admin session"}, status_code=400)
    db, own = _session(request)
    try:
        send_test(db, admin_user_id)
        return JSONResponse({"sent": True})
    finally:
        if own:
            db.close()
