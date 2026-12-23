#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only activation dashboard: A1 funnel, A2 causes, B2 gift funnel and
feedback summary. Aggregate/pseudonymous data only."""
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse
from starlette_admin import CustomView, route

from backend.app.admin.roles import Tier, can_read
from backend.app.database import SessionLocal
from backend.app.services.analytics import events as ev
from backend.app.services.analytics.activation_report import build_activation_report
from backend.app.services.analytics.cause_report import (
    build_cause_report, feedback_summary)


def _session(request: Request) -> tuple[Session, bool]:
    session = getattr(request.state, "session", None)
    if session is not None:
        return session, False
    return SessionLocal(), True


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _report_payload(db: Session, start: str, end: str,
                    cutoff: str | None) -> dict:
    try:
        report = build_activation_report(db, start, end, data_cutoff=cutoff)
    except ValueError as exc:
        return {"error": str(exc)}
    causes = build_cause_report(report, feedback=feedback_summary(db))
    return {
        "report": report,
        "causes": causes,
        "gift_funnel": ev.welcome_gift_funnel(db),
        "feedback": feedback_summary(db),
    }


_PAGE = r"""<!doctype html>
<html lang="fa" dir="rtl"><head><meta charset="utf-8">
<title>فعال‌سازی و بازگشت</title>
<style>
 body{font-family:Vazirmatn,Tahoma,sans-serif;background:#f7f7f5;margin:0;padding:24px;color:#1f2937}
 h1{font-size:20px;margin:0 0 4px}.muted{color:#6b7280;font-size:13px}
 .bar{display:flex;gap:8px;margin:14px 0;flex-wrap:wrap;align-items:center}
 button{border:0;border-radius:10px;padding:9px 13px;font-family:inherit;font-size:13px;cursor:pointer;background:#111827;color:#fff}
 input{font-family:inherit;font-size:12.5px;padding:8px;border:1px solid #d1d5db;border-radius:9px;background:#fff}
 pre{background:#111827;color:#f9fafb;border-radius:10px;padding:12px;font-size:11.5px;overflow:auto;direction:ltr;text-align:left}
 .card{background:#fff;border-radius:12px;padding:14px;margin:12px 0;box-shadow:0 1px 3px rgba(0,0,0,.08)}
</style></head><body>
<h1>فعال‌سازی و بازگشت</h1>
<div class="muted">گزارش فقط‌خواندنی A1/A2، قیف هدیهٔ B2 و نمونهٔ نظرسنجی — بدون شماره و متن شخصی</div>
<div class="bar">
 <label>شروع <input id="start" dir="ltr" value="2026-11-01T00:00:00"></label>
 <label>پایان <input id="end" dir="ltr" value="2026-12-05T00:00:00"></label>
 <label>قطع داده <input id="cutoff" dir="ltr" placeholder="اختیاری"></label>
 <button onclick="loadReport()">نمایش گزارش</button>
 <button onclick="loadGift()">قیف هدیه</button>
</div>
<div id="out"></div>
<script>
const BASE = location.pathname.replace(/\/+$/, '');
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function getJson(url){ const r = await fetch(url,{credentials:'same-origin'}); return r.json(); }
function show(obj){ document.getElementById('out').innerHTML = '<div class="card"><pre>'+esc(JSON.stringify(obj,null,2))+'</pre></div>'; }
async function loadReport(){
  const q = new URLSearchParams({start:document.getElementById('start').value, end:document.getElementById('end').value});
  if(document.getElementById('cutoff').value) q.set('data_cutoff', document.getElementById('cutoff').value);
  show(await getJson(BASE + '/api/report?' + q.toString()));
}
async function loadGift(){ show(await getJson(BASE + '/api/gift-funnel')); }
loadGift();
</script></body></html>"""


class ActivationView(CustomView):
    menu_label = "فعال‌سازی"
    icon = "fa fa-chart-line"
    path = "/activation"
    tier = Tier.OPERATIONAL

    def is_accessible(self, request: Request) -> bool:
        role = getattr(getattr(request, "state", None), "admin_role", None)
        return can_read(role, self.tier)

    @route("")
    async def index(self, request: Request):
        return HTMLResponse(_PAGE)

    @route("/api/report", methods=["GET"])
    async def api_report(self, request: Request):
        start = request.query_params.get("start") or ""
        end = request.query_params.get("end") or ""
        cutoff = request.query_params.get("data_cutoff") or None

        def run():
            db, own = _session(request)
            try:
                return JSONResponse(_report_payload(db, start, end, cutoff))
            finally:
                if own:
                    db.close()
        return await run_in_threadpool(run)

    @route("/api/gift-funnel", methods=["GET"])
    async def api_gift(self, request: Request):
        def run():
            db, own = _session(request)
            try:
                return JSONResponse({
                    "gift_funnel": ev.welcome_gift_funnel(db),
                    "feedback": feedback_summary(db),
                })
            finally:
                if own:
                    db.close()
        return await run_in_threadpool(run)
