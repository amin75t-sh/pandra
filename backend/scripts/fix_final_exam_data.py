#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Mechanical clean-up of OCR noise in the final exam bank, on every exam
(published or draft). Dry run by default: it prints each change and writes
nothing until --apply.

  1. Duration: a time that is not a multiple of 5 (or outside the 40–180
     ingest accepted) is an OCR misread. Reversed digits come first: an RTL
     text layer stores «۸۵ دقیقه» as «58» (فارسی ۱ شهریور ۱۴۰۲). Otherwise it
     becomes the usual duration of the same subject and grade, else 90
     (فیزیک ۱ خرداد ۱۴۰۲ «111»: that PDF's digit font reads ۱۴۰۲ as 1011).
  2. Sign-off line: the paper's closing wish («موفق باشید»، «پیروز و سربلند
     باشید»، «نرجو لكم التوفيق و النجاح») read as the tail of the last
     question. Only whole trailing lines are dropped, never words inside a
     sentence.

Split harakat («قا َل»، «حضر ِت َغنا») are NOT touched: the PDF text layer puts
a mark before its letter as often as after, so closing the space glues words
together («وَخيلتاشان»). Those need a re-read of the page, not a regex.

Back up the database first:

    cp output/roadmaps.db output/roadmaps.db.bak-$(date +%F)-fix-data
    python -m backend.scripts.fix_final_exam_data            # dry run
    python -m backend.scripts.fix_final_exam_data --apply
"""
import argparse
import re
import sys
from collections import Counter, defaultdict

MIN_DURATION, MAX_DURATION, DEFAULT_DURATION = 40, 180, 90

_HARAKAT_RE = re.compile("[ً-ْٰ]")
_STRIP = "«»\"'“”.!()*ـ \t"
_CLOSING = [re.compile(p, re.I) for p in (
    r"^(در\s*پناه\s*\S+\s*)?(موفق|پیروز|سربلند|موید|مؤید)(\s*(و|،)?\s*(موفق|پیروز|سربلند|موید|مؤید))*\s*باشید$",
    r"^با\s*آرزوی\s*(موفقیت|توفیق|سلامتی|بهترین)",
    r"^نرجو\s*ل[كک]م\b.*(التوفيق|التوفیق|النجاح)",
    r"^good\s*luck",
)]


def valid_duration(minutes) -> bool:
    return isinstance(minutes, int) and minutes % 5 == 0 and MIN_DURATION <= minutes <= MAX_DURATION


def usual_duration(durations) -> int:
    """The most common valid duration among an exam's siblings; 90 if none."""
    ok = Counter(d for d in durations if valid_duration(d))
    return ok.most_common(1)[0][0] if ok else DEFAULT_DURATION


def fixed_duration(minutes, siblings) -> int:
    """The duration a misread one should have been: its digits reversed if
    that reads as a real duration, else the siblings' usual time."""
    if isinstance(minutes, int):
        reversed_ = int(str(minutes)[::-1])
        if valid_duration(reversed_):
            return reversed_
    return usual_duration(siblings)


def is_closing_line(line: str) -> bool:
    bare = _HARAKAT_RE.sub("", line).strip(_STRIP)
    return bool(bare) and len(bare) <= 80 and any(p.search(bare) for p in _CLOSING)


def strip_closing(body: str) -> str:
    """Drop trailing sign-off lines; the body is returned unchanged if that
    would leave nothing."""
    lines = body.rstrip().split("\n")
    while len(lines) > 1 and (not lines[-1].strip() or is_closing_line(lines[-1])):
        lines.pop()
    out = "\n".join(lines).rstrip()
    return out if out.strip() and not is_closing_line(out) else body


def plan(exams):
    """[(exam, new_duration | None, [(question, new_body_md)])] for every exam
    that needs a change. Pure: reads the ORM objects, mutates nothing."""
    siblings = defaultdict(list)
    for e in exams:
        siblings[(e.subject, e.grade)].append(e.duration_minutes)
    out = []
    for e in exams:
        dur = None
        if not valid_duration(e.duration_minutes):
            dur = fixed_duration(e.duration_minutes, siblings[(e.subject, e.grade)])
        edits = []
        for q in e.questions:
            body = strip_closing(q.body_md)
            if body != q.body_md:
                edits.append((q, body))
        if dur is not None or edits:
            out.append((e, dur, edits))
    return out


def _short(s: str, n: int = 70) -> str:
    s = s.replace("\n", " ⏎ ")
    return s if len(s) <= n else "…" + s[-n:]


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Fix OCR noise in final exams (durations, sign-off lines).")
    p.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    a = p.parse_args(argv)

    from backend.app.database import SessionLocal, init_db
    from backend.app.models.final_exam import FinalExam

    init_db()
    db = SessionLocal()
    try:
        exams = db.query(FinalExam).order_by(FinalExam.grade, FinalExam.subject, FinalExam.session_label).all()
        changes = plan(exams)
        n_dur = n_body = 0
        for e, dur, edits in changes:
            print(f"# {e.title_fa} · {e.session_label} · {','.join(e.tracks or [])} [{e.status}] ({e.id[:8]})")
            if dur is not None:
                n_dur += 1
                print(f"   duration {e.duration_minutes} → {dur}")
                if a.apply:
                    e.duration_minutes = dur
            for q, new in edits:
                n_body += 1
                print(f"   q{q.label}: {_short(q.body_md)}\n{'':>{len(q.label) + 5}}→ {_short(new)}")
                if a.apply:
                    q.body_md = new
        print(f"\n{len(exams)} exams scanned · {n_dur} durations · {n_body} sign-off lines")
        if a.apply:
            db.commit()
            print("applied.")
        else:
            print("dry run — nothing written. Re-run with --apply.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
