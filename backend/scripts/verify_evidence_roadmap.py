#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Exercise a real roadmap API from structure creation through every lesson.

This creates normal user-owned roadmap and lesson records. It never seeds or
changes the textbook corpus.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request


UNSUPPORTED_TITLE_TERMS = ("هوکل", "نیتراسیون", "فریدل", "سولفوناسیون")


def evaluate_report(runtime: dict, roadmap: dict, lessons: list[dict]) -> dict:
    nodes = roadmap.get("nodes") or []
    titles = " ".join(str(node.get("header") or "") for node in nodes)
    anchored_nodes = sum(bool(node.get("source_chunk_ids")) for node in nodes)
    grounded_lessons = sum(
        lesson.get("grounding_status") in {"fully_grounded", "partially_grounded"}
        and bool(lesson.get("lesson_steps"))
        for lesson in lessons
    )
    unsupported_titles = [term for term in UNSUPPORTED_TITLE_TERMS if term in titles]
    success = all([
        runtime.get("evidence_first_enabled") is True,
        runtime.get("reranker_enabled") is False,
        bool(nodes),
        anchored_nodes == len(nodes),
        len(lessons) == len(nodes),
        grounded_lessons == len(nodes),
        not unsupported_titles,
    ])
    return {
        "success": success,
        "roadmap_id": roadmap.get("roadmap_id"),
        "node_count": len(nodes),
        "anchored_node_count": anchored_nodes,
        "grounded_lesson_count": grounded_lessons,
        "unsupported_title_terms": unsupported_titles,
        "evidence_first_enabled": runtime.get("evidence_first_enabled"),
        "reranker_enabled": runtime.get("reranker_enabled"),
    }


class APIClient:
    def __init__(self, base_url: str, token: str | None = None):
        self.base_url = base_url.rstrip("/")
        self.token = token

    def request(self, method: str, path: str, body: dict | None = None) -> dict:
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request = urllib.request.Request(
            self.base_url + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"{method} {path} -> HTTP {exc.code}: {detail}") from exc

    def authenticate(self, phone: str, otp_code: str | None = None) -> None:
        requested = self.request("POST", "/auth/request-otp", {"phone": phone})
        code = otp_code or requested.get("dev_code")
        if not code:
            raise RuntimeError("OTP dev_code is disabled; provide --otp-code or --token")
        verified = self.request(
            "POST", "/auth/verify-otp", {"phone": phone, "code": str(code)})
        self.token = verified["token"]


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8680/api")
    parser.add_argument("--topic", default="بنزن را از پایه و کامل توضیح بده")
    parser.add_argument("--subject", default="شیمی")
    parser.add_argument("--token", default=os.environ.get("ROADMAP_VERIFY_TOKEN"))
    parser.add_argument("--phone", default=os.environ.get("ROADMAP_VERIFY_PHONE", "09120000000"))
    parser.add_argument("--otp-code", default=os.environ.get("ROADMAP_VERIFY_OTP"))
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    client = APIClient(args.base_url, token=args.token)
    if not client.token:
        client.authenticate(args.phone, args.otp_code)

    runtime = client.request("GET", "/roadmaps/debug/runtime")
    roadmap = client.request("POST", "/roadmaps/generate/structure", {
        "user_request": args.topic,
        "role": "student",
        "metadata": {"subject": args.subject},
    })
    roadmap_id = roadmap["roadmap_id"]
    lessons = []
    for node in roadmap.get("nodes") or []:
        node_id = node["id"]
        client.request("POST", f"/roadmaps/{roadmap_id}/items/{node_id}/detail")
        lessons.append(client.request(
            "POST", f"/roadmaps/{roadmap_id}/items/{node_id}/lesson",
            {"regenerate": False},
        ))

    report = evaluate_report(runtime, roadmap, lessons)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["success"] else 1


if __name__ == "__main__":
    sys.exit(main())
