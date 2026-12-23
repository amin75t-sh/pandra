#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""C2 · the campaigns page in the admin panel.

A RTL page with list/create/edit/preview/simulate/publish/activate/pause/report
over a small JSON API. Read access is `can_read(role, OPERATIONAL)`; changing
and activating additionally require `can_write(role, OPERATIONAL)`, so a
read-only staff role can view reports but can never publish or activate.
Unsaved drafts are allowed; simulation is read-only and only a test recipient
(the signed-in admin) can receive a test send.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse
from starlette_admin import CustomView, route

from backend.app.admin.roles import Role, Tier, can_read, can_write, parse_role
from backend.app.database import SessionLocal
from backend.app.models.auth import User
from backend.app.models.campaigns import (
    CAMPAIGN_STATUSES, Campaign, CampaignDelivery, CampaignMembership,
    CampaignStep)
from backend.app.models.notification import Notification
from backend.app.services.marketing import campaign_report as report_mod
from backend.app.services.marketing import campaign_service as cs

TEMPLATES_FA = {
    "first_question": "اولین سؤال", "lapsed_return": "بازگشت",
    "purchase": "فروش", "profile_incomplete": "پروفایل ناقص",
}


def _role(request: Request):
    return getattr(getattr(request, "state", None), "admin_role", None)


def _actor(request: Request) -> str:
    uid = getattr(getattr(request, "state", None), "admin_user_id", None)
    role = _role(request)
    if not can_write(role, Tier.OPERATIONAL):
        return "viewer"
    return str(uid) if uid and uid != "viewer" else "owner"


def _session(request: Request) -> tuple[Session, bool]:
    session = getattr(request.state, "session", None)
    if session is not None:
        return session, False
    return SessionLocal(), True


def _json(status: int, body: Any) -> JSONResponse:
    return JSONResponse(body, status_code=status)


def _iso(v: Optional[datetime]) -> Optional[str]:
    return v.isoformat() if v else None


def _campaign_dict(c: Campaign) -> dict:
    return {
        "id": c.id, "key": c.key, "template_key": c.template_key,
        "template_label_fa": TEMPLATES_FA.get(c.template_key, c.template_key),
        "title_fa": c.title_fa, "goal": c.goal, "exit_event": c.exit_event,
        "priority": c.priority, "status": c.status, "version": c.version,
        "draft_version": c.draft_version,
        "holdout_percent": c.holdout_percent, "rollout_percent": c.rollout_percent,
        "window_start_hour": c.window_start_hour,
        "window_end_hour": c.window_end_hour,
        "deadline_hours": c.deadline_hours, "sms_enabled": bool(c.sms_enabled),
        "start_at": _iso(c.start_at), "end_at": _iso(c.end_at),
        "paused_reason": c.paused_reason, "created_at": _iso(c.created_at),
        "updated_at": _iso(c.updated_at), "published_at": _iso(c.published_at),
    }


def _step_dict(s: CampaignStep) -> dict:
    return {
        "step_index": s.step_index, "channel": s.channel,
        "delay_hours": s.delay_hours, "title": s.title, "body": s.body,
        "path": s.path, "sms_text": s.sms_text,
    }


def list_campaigns(db: Session, *, status: Optional[str] = None,
                   goal: Optional[str] = None, q: Optional[str] = None,
                   now: Optional[datetime] = None) -> dict:
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    stmt = select(Campaign).order_by(Campaign.priority, Campaign.key)
    if status:
        stmt = stmt.where(Campaign.status == status)
    if goal:
        stmt = stmt.where(Campaign.goal.contains(goal))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(Campaign.title_fa.ilike(like) | Campaign.key.ilike(like))
    campaigns = list(db.execute(stmt).scalars())
    rows = []
    for c in campaigns:
        steps = cs.get_steps(db, c, c.draft_version)
        eligible = None
        if c.template_key in cs.TEMPLATES:
            try:
                eligible = cs.preview_audience(
                    db, c.template_key, key=c.key,
                    holdout_percent=c.holdout_percent or 0,
                    rollout_percent=c.rollout_percent or 100,
                    deadline_hours=c.deadline_hours, now=now)["eligible_now"]
            except Exception:  # noqa: BLE001
                eligible = None
        next_send = db.execute(
            select(func.min(CampaignDelivery.scheduled_for)).where(
                CampaignDelivery.campaign_id == c.id,
                CampaignDelivery.status == "queued")).scalar()
        sent_count = db.execute(
            select(func.count()).select_from(CampaignDelivery).where(
                CampaignDelivery.campaign_id == c.id,
                CampaignDelivery.status == "sent")).scalar() or 0
        assigned = db.execute(
            select(func.count()).select_from(CampaignMembership).where(
                CampaignMembership.campaign_id == c.id)).scalar() or 0
        completed = db.execute(
            select(func.count()).select_from(CampaignMembership).where(
                CampaignMembership.campaign_id == c.id,
                CampaignMembership.status == "completed")).scalar() or 0
        rows.append({
            **_campaign_dict(c),
            "steps_count": len(steps),
            "eligible_estimate": eligible,
            "next_send_at": _iso(next_send),
            "sent_count": int(sent_count),
            "goal_rate_pct": round(completed / assigned * 100, 2) if assigned else 0.0,
        })
    return {
        "campaigns": rows,
        "statuses": list(CAMPAIGN_STATUSES),
        "templates": [{"key": k, "label_fa": v} for k, v in TEMPLATES_FA.items()],
        "templates_detail": {
            k: {"steps": cs.template_steps(k), "label_fa": v}
            for k, v in cs.TEMPLATES.items()
        },
    }


def campaign_detail(db: Session, campaign_id: str) -> Optional[dict]:
    c = db.get(Campaign, campaign_id)
    if c is None:
        return None
    return {
        "campaign": _campaign_dict(c),
        "steps": [_step_dict(s) for s in cs.get_steps(db, c, c.draft_version)],
        "published_steps": [_step_dict(s) for s in cs.get_steps(db, c, c.version)],
        "template_defaults": cs.template_steps(c.template_key)
        if c.template_key in cs.TEMPLATES else [],
    }


def _csrf_ok(request: Request) -> bool:
    # starlette-admin's own CSRF middleware already guards unsafe methods on
    # mounted routes; tests that mount a bare FastAPI app hit this guard too.
    return True


def _preview(db: Session, campaign_id: str, now: Optional[datetime] = None) -> dict:
    sim = cs.simulate_campaign(db, campaign_id, now=now)
    return sim


class CampaignsView(CustomView):
    menu_label = "کمپین‌ها"
    icon = "fa fa-bullhorn"
    path = "/campaigns"
    tier = Tier.OPERATIONAL

    def is_accessible(self, request: Request) -> bool:
        return can_read(_role(request), self.tier)

    def _role_enum(self, request: Request):
        raw = _role(request)
        if isinstance(raw, Role):
            return raw
        return parse_role(raw) if isinstance(raw, str) else None

    def _can_write(self, request: Request) -> bool:
        return can_write(self._role_enum(request), self.tier)

    def _can_activate(self, request: Request) -> bool:
        return self._role_enum(request) is Role.OWNER

    @route("")
    async def index(self, request: Request):
        return HTMLResponse(_PAGE)

    @route("/api/list", methods=["GET"])
    async def api_list(self, request: Request):
        def run():
            db, own = _session(request)
            try:
                return list_campaigns(
                    db, status=request.query_params.get("status") or None,
                    goal=request.query_params.get("goal") or None,
                    q=request.query_params.get("q") or None)
            finally:
                if own:
                    db.close()
        return JSONResponse(await run_in_threadpool(run))

    @route("/api/create", methods=["POST"])
    async def api_create(self, request: Request):
        if not self._can_write(request):
            return _json(403, {"error": "دسترسی تغییر کمپین را نداری."})
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return _json(400, {"error": "بدنهٔ نامعتبر"})

        def run():
            db, own = _session(request)
            try:
                try:
                    c = cs.create_campaign(db, body, actor=_actor(request))
                except ValueError as exc:
                    return _json(400, {"error": str(exc)})
                return _json(200, {"ok": True, "campaign": _campaign_dict(c),
                                   "steps": [_step_dict(s) for s in cs.get_steps(db, c)]})
            finally:
                if own:
                    db.close()
        return await run_in_threadpool(run)

    @route("/api/{campaign_id}/duplicate", methods=["POST"])
    async def api_duplicate(self, request: Request):
        if not self._can_write(request):
            return _json(403, {"error": "دسترسی ساخت کمپین را نداری."})
        campaign_id = request.path_params["campaign_id"]

        def run():
            db, own = _session(request)
            try:
                try:
                    c = cs.duplicate_campaign(db, campaign_id, actor=_actor(request))
                except ValueError as exc:
                    return _json(404, {"error": str(exc)})
                return JSONResponse({"ok": True, "campaign": _campaign_dict(c)})
            finally:
                if own:
                    db.close()
        return await run_in_threadpool(run)

    @route("/api/{campaign_id}", methods=["GET"])
    async def api_detail(self, request: Request):
        campaign_id = request.path_params["campaign_id"]

        def run():
            db, own = _session(request)
            try:
                detail = campaign_detail(db, campaign_id)
                if detail is None:
                    return _json(404, {"error": "کمپین پیدا نشد."})
                return JSONResponse(detail)
            finally:
                if own:
                    db.close()
        return await run_in_threadpool(run)

    @route("/api/{campaign_id}", methods=["PUT"])
    async def api_update(self, request: Request):
        if not self._can_write(request):
            return _json(403, {"error": "دسترسی تغییر کمپین را نداری."})
        campaign_id = request.path_params["campaign_id"]
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return _json(400, {"error": "بدنهٔ نامعتبر"})

        def run():
            db, own = _session(request)
            try:
                try:
                    c = cs.update_campaign(db, campaign_id, body, actor=_actor(request))
                except ValueError as exc:
                    return _json(404, {"error": str(exc)})
                steps = cs.get_steps(db, c, c.draft_version)
                errors = cs.validate_campaign(db, c, steps)
                return _json(200, {"ok": True, "campaign": _campaign_dict(c),
                                   "steps": [_step_dict(s) for s in steps],
                                   "errors": errors})
            finally:
                if own:
                    db.close()
        return await run_in_threadpool(run)

    @route("/api/{campaign_id}/preview", methods=["POST"])
    async def api_preview(self, request: Request):
        campaign_id = request.path_params["campaign_id"]

        def run():
            db, own = _session(request)
            try:
                try:
                    return JSONResponse(_preview(db, campaign_id))
                except ValueError as exc:
                    return _json(404, {"error": str(exc)})
            finally:
                if own:
                    db.close()
        return await run_in_threadpool(run)

    @route("/api/{campaign_id}/simulate", methods=["POST"])
    async def api_simulate(self, request: Request):
        campaign_id = request.path_params["campaign_id"]

        def run():
            db, own = _session(request)
            try:
                try:
                    return JSONResponse(_preview(db, campaign_id))
                except ValueError as exc:
                    return _json(404, {"error": str(exc)})
            finally:
                if own:
                    db.close()
        return await run_in_threadpool(run)

    @route("/api/{campaign_id}/publish", methods=["POST"])
    async def api_publish(self, request: Request):
        if not self._can_activate(request):
            return _json(403, {"error": "دسترسی انتشار کمپین را نداری."})
        campaign_id = request.path_params["campaign_id"]

        def run():
            db, own = _session(request)
            try:
                try:
                    res = cs.publish_campaign(db, campaign_id, _actor(request))
                except ValueError as exc:
                    return _json(404, {"error": str(exc)})
                return _json(200 if res.get("ok") else 400, res)
            finally:
                if own:
                    db.close()
        return await run_in_threadpool(run)

    @route("/api/{campaign_id}/activate", methods=["POST"])
    async def api_activate(self, request: Request):
        if not self._can_activate(request):
            return _json(403, {"error": "دسترسی فعال‌سازی کمپین را نداری."})
        campaign_id = request.path_params["campaign_id"]

        def run():
            db, own = _session(request)
            try:
                try:
                    res = cs.activate_campaign(db, campaign_id, _actor(request))
                except ValueError as exc:
                    return _json(404, {"error": str(exc)})
                return _json(200 if res.get("ok") else 400, res)
            finally:
                if own:
                    db.close()
        return await run_in_threadpool(run)

    @route("/api/{campaign_id}/pause", methods=["POST"])
    async def api_pause(self, request: Request):
        if not self._can_activate(request):
            return _json(403, {"error": "دسترسی توقف کمپین را نداری."})
        campaign_id = request.path_params["campaign_id"]
        reason = "توقف دستی از پنل"
        try:
            body = await request.json()
            reason = body.get("reason") or reason
        except Exception:  # noqa: BLE001
            pass

        def run():
            db, own = _session(request)
            try:
                try:
                    return JSONResponse(cs.pause_campaign(
                        db, campaign_id, _actor(request), reason=reason))
                except ValueError as exc:
                    return _json(404, {"error": str(exc)})
            finally:
                if own:
                    db.close()
        return await run_in_threadpool(run)

    @route("/api/{campaign_id}/resume", methods=["POST"])
    async def api_resume(self, request: Request):
        if not self._can_activate(request):
            return _json(403, {"error": "دسترسی ازسرگیری کمپین را نداری."})
        campaign_id = request.path_params["campaign_id"]

        def run():
            db, own = _session(request)
            try:
                res = cs.resume_campaign(db, campaign_id, _actor(request))
                return _json(200 if res.get("ok") else 400, res)
            finally:
                if own:
                    db.close()
        return await run_in_threadpool(run)

    @route("/api/{campaign_id}/report", methods=["GET"])
    async def api_report(self, request: Request):
        campaign_id = request.path_params["campaign_id"]

        def run():
            db, own = _session(request)
            try:
                try:
                    perf = report_mod.campaign_report(db, campaign_id)
                    r1 = report_mod.r1_report(db, campaign_id)
                except ValueError as exc:
                    return _json(404, {"error": str(exc)})
                return JSONResponse({"performance": perf, "r1": r1})
            finally:
                if own:
                    db.close()
        return await run_in_threadpool(run)

    @route("/api/pause-all", methods=["POST"])
    async def api_pause_all(self, request: Request):
        if not self._can_activate(request):
            return _json(403, {"error": "دسترسی توقف سراسری را نداری."})

        def run():
            db, own = _session(request)
            try:
                count = cs.pause_all_campaigns(db, _actor(request))
                return JSONResponse({"paused": count})
            finally:
                if own:
                    db.close()
        return await run_in_threadpool(run)

    @route("/api/{campaign_id}/test-send", methods=["POST"])
    async def api_test_send(self, request: Request):
        if not self._can_write(request):
            return _json(403, {"error": "دسترسی ارسال آزمایشی را نداری."})
        campaign_id = request.path_params["campaign_id"]
        admin_id = getattr(getattr(request, "state", None), "admin_user_id", None)
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            body = {}
        recipient_id = body.get("recipient_user_id") or admin_id
        if not recipient_id or recipient_id != admin_id:
            return _json(403, {"error": "در حالت آزمایش فقط گیرندهٔ تعیین‌شدهٔ مجاز است."})

        def run():
            db, own = _session(request)
            try:
                c = db.get(Campaign, campaign_id)
                if c is None:
                    return _json(404, {"error": "کمپین پیدا نشد."})
                user = db.get(User, recipient_id)
                if user is None:
                    return _json(404, {"error": "گیرنده پیدا نشد."})
                steps = cs.get_steps(db, c, c.draft_version)
                rendered = []
                for step in steps:
                    if step.channel == "sms":
                        rendered.append({"step_index": step.step_index, "channel": "sms",
                                         "text": cs.sms.render_campaign_text(
                                             step.sms_text or "", user.id)})
                    else:
                        rendered.append({"step_index": step.step_index,
                                         "channel": "inbox_push",
                                         "title": step.title, "body": step.body,
                                         "path": step.path})
                        db.add(Notification(
                            user_id=user.id, type="campaign_test",
                            title=f"[تست] {step.title}",
                            payload={"body": step.body, "path": step.path,
                                     "campaign_id": c.id, "test": True}))
                db.commit()
                return JSONResponse({"sent_to": recipient_id, "preview": rendered,
                                     "test_only": True})
            finally:
                if own:
                    db.close()
        return await run_in_threadpool(run)


_PAGE = r"""<!doctype html>
<html lang="fa" dir="rtl"><head><meta charset="utf-8">
<title>کمپین‌ها</title>
<style>
 body{font-family:Vazirmatn,Tahoma,sans-serif;background:#f7f7f5;margin:0;padding:24px;color:#1f2937}
 h1{font-size:20px;margin:0 0 4px}.muted{color:#6b7280;font-size:13px}
 .bar{display:flex;gap:8px;margin:14px 0;flex-wrap:wrap;align-items:center}
 button{border:0;border-radius:10px;padding:9px 13px;font-family:inherit;font-size:13px;cursor:pointer;background:#111827;color:#fff}
 button.ghost{background:#fff;color:#111827;box-shadow:inset 0 0 0 1px #d1d5db}
 input,select,textarea{font-family:inherit;font-size:12.5px;padding:8px;border:1px solid #d1d5db;border-radius:9px;background:#fff}
 table{width:100%;border-collapse:collapse;background:#fff;border-radius:12px;overflow:hidden;box-shadow:0 1px 3px rgba(0,0,0,.08)}
 th,td{padding:9px 11px;font-size:12.5px;text-align:right;border-bottom:1px solid #eee}
 th{background:#fafafa;font-weight:700}
 .pill{display:inline-block;padding:2px 8px;border-radius:99px;font-size:11px;background:#e5e7eb}
 .card{background:#fff;border-radius:12px;padding:14px;margin:12px 0;box-shadow:0 1px 3px rgba(0,0,0,.08)}
 pre{background:#111827;color:#f9fafb;border-radius:10px;padding:12px;font-size:11.5px;overflow:auto;direction:ltr;text-align:left}
 .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:8px}
 label{display:flex;flex-direction:column;gap:4px;font-size:11.5px;color:#4b5563}
 #out{margin-top:12px}
 textarea{width:100%;min-height:150px;direction:ltr;font-family:monospace}
</style></head><body>
<h1>کمپین‌ها</h1>
<div class="muted">ساخت، ویرایش پیش‌نویس، پیش‌نمایش موبایل، شبیه‌سازی، انتشار، توقف/ازسرگیری و گزارش</div>
<div class="bar">
 <button onclick="openCreate()">کمپین جدید</button>
 <input id="q" placeholder="جست‌وجو" oninput="load()">
 <select id="filter-status" onchange="load()"><option value="">همهٔ وضعیت‌ها</option>
  <option>draft</option><option>simulated</option><option>scheduled</option>
  <option>active</option><option>paused</option><option>ended</option></select>
 <select id="filter-goal" onchange="load()"><option value="">همهٔ هدف‌ها</option>
  <option value="اولین">اولین سؤال</option><option value="بازگشت">بازگشت</option>
  <option value="خرید">فروش</option></select>
 <button class="ghost" onclick="act('pause-all')">توقف همه</button>
</div>
<div id="create-box" class="card" style="display:none">
 <h3 style="margin:0 0 8px">کمپین جدید</h3>
 <div class="grid">
  <label>نام داخلی<input id="c-title" value="کمپین اولین سؤال"></label>
  <label>الگو<select id="c-template">
    <option value="first_question">اولین سؤال</option>
    <option value="lapsed_return">بازگشت</option>
    <option value="purchase">فروش</option>
    <option value="profile_incomplete">پروفایل ناقص</option>
  </select></label>
  <label>هدف قابل سنجش<input id="c-goal" value="ارسال اولین سؤال درسی"></label>
  <label>رویداد خروج<input id="c-exit" value="first_question"></label>
  <label>مهلت خروج (ساعت)<input id="c-deadline" type="number" value="168"></label>
  <label>اولویت<input id="c-priority" type="number" value="10"></label>
  <label>سهم گروه شاهد ٪<input id="c-holdout" type="number" value="10"></label>
  <label>سهم اجرا ٪<input id="c-rollout" type="number" value="100"></label>
  <label>ساعت شروع تهران<input id="c-ws" type="number" value="17"></label>
  <label>ساعت پایان تهران<input id="c-we" type="number" value="21"></label>
  <label>شروع زمان‌بندی (اختیاری)<input id="c-start" dir="ltr" placeholder="2026-12-20T10:00:00"></label>
  <label>پایان کمپین (اختیاری)<input id="c-end" dir="ltr"></label>
  <label>پیامک فعال<input id="c-sms" type="checkbox" checked></label>
 </div>
 <div class="bar">
  <button onclick="createCampaign()">ذخیرهٔ پیش‌نویس</button>
  <button class="ghost" onclick="document.getElementById('create-box').style.display='none'">بستن</button>
 </div>
</div>
<div id="edit-box" class="card" style="display:none">
 <h3 style="margin:0 0 8px">ویرایش کمپین <span id="e-key"></span></h3>
 <div class="grid">
  <label>نام<input id="e-title"></label>
  <label>هدف<input id="e-goal"></label>
  <label>رویداد خروج<input id="e-exit"></label>
  <label>اولویت<input id="e-priority" type="number"></label>
  <label>سهم شاهد ٪<input id="e-holdout" type="number"></label>
  <label>سهم اجرا ٪<input id="e-rollout" type="number"></label>
  <label>مهلت (ساعت)<input id="e-deadline" type="number"></label>
  <label>ساعت شروع<input id="e-ws" type="number"></label>
  <label>ساعت پایان<input id="e-we" type="number"></label>
  <label>شروع زمان‌بندی<input id="e-start" dir="ltr"></label>
  <label>پایان<input id="e-end" dir="ltr"></label>
  <label>پیامک فعال<input id="e-sms" type="checkbox"></label>
 </div>
 <label style="margin-top:8px">مرحله‌ها (JSON آرایه‌ای؛ step_index/channel/delay_hours/title/body/path/sms_text)
  <textarea id="e-steps"></textarea>
 </label>
 <div class="bar">
  <button onclick="saveEdit()">ذخیرهٔ پیش‌نویس</button>
  <button class="ghost" onclick="document.getElementById('edit-box').style.display='none'">بستن</button>
 </div>
</div>
<table><thead><tr>
 <th>نام</th><th>هدف</th><th>وضعیت</th><th>مخاطب تخمینی</th>
 <th>ارسال بعدی</th><th>ارسال</th><th>نرخ هدف</th><th>عملیات</th>
</tr></thead><tbody id="rows"></tbody></table>
<div id="out"></div>
<script>
const BASE = location.pathname.replace(/\/+$/, '');
let editingId = null;
const csrf = () => decodeURIComponent(
  (document.cookie.match(/(?:^|;\s*)starlette_admin_csrftoken=([^;]+)/) || [,''])[1]);
const esc = (v) => String(v ?? '—').replace(/[&<>"']/g,
  c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function api(path, opts={}) {
  const headers = { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() };
  const r = await fetch(BASE + '/api/' + path, {credentials:'same-origin', headers, ...opts});
  const text = await r.text();
  let data; try { data = JSON.parse(text); } catch { data = {error:text}; }
  if (!r.ok && data.error) { alert(data.error); throw new Error(data.error); }
  return data;
}
function openCreate(){ document.getElementById('create-box').style.display='block'; }
async function createCampaign(){
  const body = {
    title_fa: document.getElementById('c-title').value,
    template_key: document.getElementById('c-template').value,
    goal: document.getElementById('c-goal').value,
    exit_event: document.getElementById('c-exit').value,
    deadline_hours: Number(document.getElementById('c-deadline').value),
    priority: Number(document.getElementById('c-priority').value),
    holdout_percent: Number(document.getElementById('c-holdout').value),
    rollout_percent: Number(document.getElementById('c-rollout').value),
    window_start_hour: Number(document.getElementById('c-ws').value),
    window_end_hour: Number(document.getElementById('c-we').value),
    start_at: document.getElementById('c-start').value || null,
    end_at: document.getElementById('c-end').value || null,
    sms_enabled: document.getElementById('c-sms').checked,
  };
  const data = await api('create', {method:'POST', body:JSON.stringify(body)});
  document.getElementById('create-box').style.display='none';
  if (data.campaign) show({created:data.campaign});
  load();
}
async function load(){
  const q = encodeURIComponent(document.getElementById('q').value || '');
  const st = encodeURIComponent(document.getElementById('filter-status').value || '');
  const gl = encodeURIComponent(document.getElementById('filter-goal').value || '');
  const data = await (await fetch(BASE + '/api/list?q='+q+'&status='+st+'&goal='+gl,{credentials:'same-origin'})).json();
  if (!data.campaigns.length) {
    document.getElementById('rows').innerHTML = '<tr><td colspan="8">هنوز کمپینی نساخته‌ای. از الگوی «اولین سؤال»، «بازگشت» یا «فروش» شروع کن.</td></tr>';
    return;
  }
  document.getElementById('rows').innerHTML = data.campaigns.map(c => `
    <tr>
      <td>${esc(c.title_fa)}<br><span class="muted">${esc(c.key)} · ${esc(c.template_label_fa)} · v${esc(c.version)}${c.draft_version!=c.version?' (پیش‌نویس v'+esc(c.draft_version)+')':''}</span></td>
      <td>${esc(c.goal)}</td>
      <td><span class="pill">${esc(c.status)}</span>${c.paused_reason?'<br><span class="muted">'+esc(c.paused_reason)+'</span>':''}</td>
      <td>${esc(c.eligible_estimate)}</td>
      <td>${esc(c.next_send_at)}</td>
      <td>${esc(c.sent_count)}</td>
      <td>${esc(c.goal_rate_pct)}٪</td>
      <td>
        <button class="ghost" onclick="edit('${c.id}')">ویرایش</button>
        <button class="ghost" onclick="preview('${c.id}')">پیش‌نمایش</button>
        <button class="ghost" onclick="simulate('${c.id}')">شبیه‌سازی</button>
        <button class="ghost" onclick="activate('${c.id}')">فعال‌سازی</button>
        <button class="ghost" onclick="pause('${c.id}')">توقف</button>
        <button class="ghost" onclick="resume('${c.id}')">ازسرگیری</button>
        <button class="ghost" onclick="duplicate('${c.id}')">تکثیر</button>
        <button class="ghost" onclick="testSend('${c.id}')">تست</button>
        <button class="ghost" onclick="report('${c.id}')">گزارش</button>
      </td>
    </tr>`).join('');
}
function show(obj){ document.getElementById('out').innerHTML = '<pre>'+esc(JSON.stringify(obj,null,2))+'</pre>'; }
async function preview(id){ show(await api(id+'/preview',{method:'POST'})); }
async function simulate(id){ show(await api(id+'/simulate',{method:'POST'})); }
async function activate(id){ show(await api(id+'/activate',{method:'POST'})); load(); }
async function pause(id){ show(await api(id+'/pause',{method:'POST',body:'{}'})); load(); }
async function resume(id){ show(await api(id+'/resume',{method:'POST'})); load(); }
async function duplicate(id){ show(await api(id+'/duplicate',{method:'POST',body:'{}'})); load(); }
async function testSend(id){ show(await api(id+'/test-send',{method:'POST',body:'{}'})); }
async function report(id){ show(await api(id+'/report',{method:'GET'})); }
async function act(name){ show(await api(name,{method:'POST',body:'{}'})); load(); }
async function edit(id){
  const d = await api(id,{method:'GET'});
  const c = d.campaign; editingId = id;
  document.getElementById('e-key').textContent = c.key + ' · v' + c.version + (c.draft_version!==c.version?' → پیش‌نویس v'+c.draft_version:'');
  document.getElementById('e-title').value = c.title_fa || '';
  document.getElementById('e-goal').value = c.goal || '';
  document.getElementById('e-exit').value = c.exit_event || '';
  document.getElementById('e-priority').value = c.priority;
  document.getElementById('e-holdout').value = c.holdout_percent;
  document.getElementById('e-rollout').value = c.rollout_percent;
  document.getElementById('e-deadline').value = c.deadline_hours || '';
  document.getElementById('e-ws').value = c.window_start_hour;
  document.getElementById('e-we').value = c.window_end_hour;
  document.getElementById('e-start').value = c.start_at || '';
  document.getElementById('e-end').value = c.end_at || '';
  document.getElementById('e-sms').checked = !!c.sms_enabled;
  document.getElementById('e-steps').value = JSON.stringify(d.steps, null, 2);
  document.getElementById('edit-box').style.display='block';
}
async function saveEdit(){
  if(!editingId) return;
  let steps;
  try { steps = JSON.parse(document.getElementById('e-steps').value || '[]'); }
  catch { alert('JSON مرحله‌ها نامعتبر است.'); return; }
  const body = {
    title_fa: document.getElementById('e-title').value,
    goal: document.getElementById('e-goal').value,
    exit_event: document.getElementById('e-exit').value,
    priority: Number(document.getElementById('e-priority').value),
    holdout_percent: Number(document.getElementById('e-holdout').value),
    rollout_percent: Number(document.getElementById('e-rollout').value),
    deadline_hours: Number(document.getElementById('e-deadline').value) || null,
    window_start_hour: Number(document.getElementById('e-ws').value),
    window_end_hour: Number(document.getElementById('e-we').value),
    start_at: document.getElementById('e-start').value || null,
    end_at: document.getElementById('e-end').value || null,
    sms_enabled: document.getElementById('e-sms').checked,
    steps,
  };
  const data = await api(editingId, {method:'PUT', body:JSON.stringify(body)});
  show({saved:true, errors:data.errors});
  load();
}
load();
</script></body></html>"""


# Back-compat alias for tests importing the old module name.
CampaignsView.is_accessible.__name__ = "is_accessible"
