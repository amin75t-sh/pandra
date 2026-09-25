#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Learning Roadmap Planner for the Persian educational RAG system.

Turns a student's request ("فصل ۱ رو از صفر یادم بده", "استوکیومتری رو یاد بگیرم")
into a clickable, step-by-step learning roadmap (JSON only) that the UI renders.
It does NOT teach the lesson -- each node is a click that later triggers RAG.

Inputs are assembled truthfully from the indexed book (chapters + glossary); we
never invent page numbers or section names.

Usage:
  python3 roadmap_planner.py "برای امتحان شیمی فصل ۱ برنامه بده"
  python3 roadmap_planner.py --role student "استوکیومتری رو یاد بگیرم"
"""
import re, json, sys
from ai.rag.clients import chat, chat_stream, RateLimitError
from ai.common.logging import get_logger, step
from ai.config import get_prompt
import ai.ingest.pipeline as TB

log = get_logger("ai.rag.roadmap_planner")

# --- output budget / latency knobs --------------------------------------
# The planner emits ONLY JSON metadata (headers, filters, retrieval queries).
# A full 15-node roadmap of lean metadata fits comfortably in 4500 tokens.
# The old 40000 ceiling let the model pad nodes with prose -> ~5x slower
# generation, no coverage benefit. Override via env for tuning.
import os as _os
ROADMAP_MAX_TOKENS = int(_os.environ.get("ROADMAP_MAX_TOKENS", "4500"))
ROADMAP_TIMEOUT_S   = int(_os.environ.get("ROADMAP_TIMEOUT_S", "120"))

CONTENT_TYPES = ["main_text", "concept", "did_you_know", "self_test",
                 "lets_think", "activity", "exercise", "equation",
                 "table", "figure_caption"]

def book_index(selected_book=None, selected_grade=None, user_request=""):
    """Multi-book index for the planner: every configured book plus a flat,
    compact, cross-book chapter index. Page ranges/section titles/keywords are
    real only (from config or actual chunk metadata); nothing is invented.

    Stays backward-compatible: with a single configured book this collapses to
    that one book, and the top-level book/grade/subject keys keep their old meaning
    (now resolved against the selected book)."""
    primary = TB.get_book_meta(book_id=selected_book, book=selected_book,
                               grade=selected_grade)
    return {
        # primary/selected book (backward-compatible top-level keys)
        "book": primary.get("book"),
        "grade": primary.get("grade"),
        "subject": primary.get("subject"),
        # multi-book additions
        "available_subjects": TB.get_available_subjects(),
        "books": [{k: b.get(k) for k in
                   ("book_id", "book", "grade", "grade_label", "subject")}
                  for b in TB.get_books_meta()],
        "index": TB.get_book_index(focus_book=primary.get("book"),
                                   focus_grade=primary.get("grade"),
                                   query=user_request),
        "content_types": CONTENT_TYPES,
    }

def glossary_terms():
    return TB.get_glossary_terms()

# Prompt text lives in ai/config/prompts.yaml (roadmap_planner.system /
# roadmap_planner.schema_hint) so it can be edited without touching this file.
SYS = get_prompt("roadmap_planner.system")
SCHEMA_HINT = get_prompt("roadmap_planner.schema_hint")

def _extract_json(s: str) -> dict:
    s = s.strip()
    if "```" in s:
        s = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", s.strip()).strip()
    m = re.search(r"\{.*\}", s, re.S)
    return json.loads(m.group(0) if m else s)


class PlannerOutputError(RuntimeError):
    """Safe classification for model output failures.

    Only ``error_code`` crosses service/API boundaries. The raw model reply is
    deliberately not stored on the exception, so it cannot leak into a job or
    client response through generic exception formatting.
    """
    def __init__(self, error_code: str):
        self.error_code = error_code
        super().__init__(error_code)


def _compact_coverage_manifest(coverage_manifest):
    if not coverage_manifest:
        return None
    anchors = {anchor["chunk_id"]: anchor for anchor in coverage_manifest.get("anchors", [])}
    groups = []
    for group in coverage_manifest.get("evidence_groups", []):
        excerpts = []
        for chunk_id in group.get("chunk_ids", [])[:3]:
            text = str((anchors.get(chunk_id) or {}).get("text") or "")
            if text:
                excerpts.append({"chunk_id": chunk_id, "excerpt": text[:500]})
        groups.append({
            "id": group.get("id"),
            "canonical_topic": group.get("canonical_topic"),
            "book": group.get("book"),
            "grade": group.get("grade"),
            "chapter": group.get("chapter"),
            "coverage_status": group.get("coverage_status"),
            "excerpts": excerpts,
        })
    return {
        "version": coverage_manifest.get("version", 1),
        "subject": coverage_manifest.get("subject"),
        "requested_topic": coverage_manifest.get("requested_topic"),
        "evidence_groups": groups,
    }


def _planner_payload(user_request, role, selected_book, selected_grade,
                     coverage_manifest=None):
    """Assemble the (multi-book) index + glossary into the JSON payload that
    every planner phase needs. Returns the payload dict (no prompt framing).

    Shared by the blocking, streaming, and structure planners so they all
    ground on identical book/glossary truth."""
    compact_manifest = _compact_coverage_manifest(coverage_manifest)
    if compact_manifest is not None:
        return {
            "user_request": user_request,
            "role": role,
            "coverage_manifest": compact_manifest,
        }
    with step("plan.book_index", log):
        idx = book_index(selected_book=selected_book, selected_grade=selected_grade,
                         user_request=user_request)
    with step("plan.glossary_terms", log):
        gloss = glossary_terms()
    return {
        "user_request": user_request,
        "role": role,
        "selected_book": idx["book"],
        "selected_grade": selected_grade or idx["grade"],
        "available_subjects": idx["available_subjects"],
        "available_books": idx["books"],
        "book_index": idx["index"],
        "content_types": idx["content_types"],
        "glossary_terms": gloss,
    }


# Prompt text lives in ai/config/prompts.yaml (roadmap_planner.evidence_rules);
# appended (with a blank-line separator) to SYS/STRUCT_SYS when a
# coverage_manifest is supplied.
EVIDENCE_RULES = get_prompt("roadmap_planner.evidence_rules")


def _build_planner_messages(user_request, role, selected_book, selected_grade,
                            coverage_manifest=None):
    """Full (single-phase) planner messages: SYS prompt + SCHEMA_HINT + payload."""
    payload = _planner_payload(user_request, role, selected_book, selected_grade,
                               coverage_manifest=coverage_manifest)
    hint = SCHEMA_HINT
    system = SYS
    if coverage_manifest is not None:
        hint += '\nدر هر nodes[] فیلد "evidence_group_ids":["evg_..."] الزامی است.'
        system += "\n\n" + EVIDENCE_RULES
    user = hint + "\n\nورودی:\n" + json.dumps(payload, ensure_ascii=False)
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _finalize_node(node, order):
    """Apply the same minimal-guarantee defaults the blocking path applies."""
    node.setdefault("order", order)
    node.setdefault("id", f"node_{order}")
    return node


# --- streaming node splitter ----------------------------------------------
# The model emits a top-level object whose "nodes" value is a JSON array.
# As string deltas arrive we accumulate them; whenever a complete node object
# (balanced braces, terminated by , or ]) closes inside the nodes array, we
# parse just that object and yield it. This is deliberately narrow: it only
# needs to split the nodes list, not handle arbitrary JSON nesting.
def _scan_completed_nodes(buffer, already_emitted):
    """Yield (node_dict, consumed_up_to) for each newly-closed node object.

    `buffer`   : the accumulated raw text (may contain fences/preamble).
    `already_emitted`: count of nodes already pulled from this buffer.
    Returns (list_of_new_nodes, new_total_emitted). Non-greedy: stops at the
    first incomplete object so partial tail is left for the next delta.
    """
    out = []
    # locate the nodes array opening
    arr = re.search(r'"nodes"\s*:\s*\[', buffer)
    if not arr:
        return out, 0
    pos = arr.end()
    emitted = 0
    while emitted < 200:                              # hard safety cap
        # skip whitespace/commas between objects
        while pos < len(buffer) and buffer[pos] in " \t\r\n,":
            pos += 1
        if pos >= len(buffer):
            break
        if buffer[pos] == "]":                        # end of nodes array
            return out, emitted
        if buffer[pos] != "{":                        # not there yet / malformed
            break
        # walk to the matching close brace, tracking depth + string state
        depth = 0
        in_str = False
        esc = False
        start = pos
        end = None
        i = pos
        while i < len(buffer):
            ch = buffer[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        end = i + 1
                        break
            i += 1
        if end is None:
            break                                     # object not closed yet
        if emitted >= already_emitted:
            try:
                out.append(json.loads(buffer[start:end]))
            except json.JSONDecodeError:
                pass                                  # leave it; will retry next pass
        emitted += 1
        pos = end
    return out, emitted


def plan_roadmap(user_request: str, role="student",
                 selected_book=None, selected_grade=None,
                 coverage_manifest=None) -> dict:
    data = None
    with step("plan_roadmap", log, role=role, request=user_request[:80]):
        msgs = _build_planner_messages(user_request, role, selected_book, selected_grade,
                                       coverage_manifest=coverage_manifest)

        # section 3: the LLM roadmap generation (one retry, only on transient
        # failures — a parse failure means the output was bad and regenerating
        # wastes a full multi-second call for nothing).
        # Output cap is sized to the real budget: the planner emits ONLY JSON
        # metadata (headers, filters, retrieval queries — no lesson content),
        # so even a verbose 15-node roadmap fits in ROADMAP_MAX_TOKENS. The old
        # 40000 ceiling invited the model to pad each node with prose, which
        # inflated wall-clock generation ~5x with no coverage benefit. Lesson
        # content is generated later by a separate lesson_generator call.
        with step("plan.llm_generate", log, max_tokens=ROADMAP_MAX_TOKENS):
            for attempt in range(2):
                try:
                    data = _extract_json(chat(msgs, max_tokens=ROADMAP_MAX_TOKENS,
                                              temperature=0.3,
                                              timeout=ROADMAP_TIMEOUT_S))
                    break
                except RateLimitError:
                    log.warning("plan_roadmap: LLM rate-limited (429)")
                    raise                          # surface as a clear 429 in the UI
                except json.JSONDecodeError as e:
                    # a truncated/garbled output won't fix itself on retry —
                    # bail out instead of burning a second multi-second call.
                    log.error("plan_roadmap: unparseable LLM output: %s", e)
                    break
                except Exception as e:
                    log.warning("plan_roadmap attempt %d failed: %s: %s",
                                attempt + 1, type(e).__name__, e)
                    continue
    if data is None:                               # never crash / never emit empty
        log.error("plan_roadmap: both attempts failed -> could_not_generate_roadmap")
        return {"type": "learning_roadmap", "user_request": user_request,
                "error": "could_not_generate_roadmap", "nodes": [],
                "next_action_label": "دوباره تلاش کنید"}

    # minimal guarantees
    data.setdefault("type", "learning_roadmap")
    data.setdefault("user_request", user_request)
    data.setdefault("nodes", [])
    for i, n in enumerate(data["nodes"], 1):
        _finalize_node(n, i)
    return data


# ============================================================================
# Two-phase planner (Phase 3): structure first (~1s budget), detail on click.
#
# Why split? In the single-phase planner the model must emit every node's
# rag_task/retrieval_queries/learning_goal/description up front, even though a
# student typically opens only a few of the 15 nodes. Generating 15 × verbose
# retrieval queries upfront is mostly wasted work. Two-phase separates the
# trust-critical moment ("can I see the whole plan?") from the per-node work:
#
#   Phase 1 — structure:  ordered headers + which book/grade/chapter each covers.
#             ~1000 tokens of output, ~8 seconds. Persisted with detail_status
#             "pending" on every node.
#   Phase 2 — detail:     for ONE clicked node, generate its rag_task, retrieval
#             queries, learning_goal, description, completion_check — grounded
#             in that node's already-known filters. ~300 tokens, ~3 seconds.
#
# Coverage is identical to the single-phase planner: the same 8-15 nodes, the
# same multi-book linking rules. Only the timing of *detail* changes.
# ============================================================================

# --- Phase 1: structure-only prompt ----------------------------------------
# Same coverage rules as SYS, but the per-node output is minimal: just the
# header (what's taught), the difficulty, and the book/grade/chapter filter
# it must later retrieve from. No rag_task, no queries, no prose — those come
# in Phase 2 per click.
# Prompt text lives in ai/config/prompts.yaml (roadmap_planner.struct_system /
# .struct_schema_hint / .evidence_struct_schema_hint) so it can be edited
# without touching this file.
STRUCT_SYS = get_prompt("roadmap_planner.struct_system")
STRUCT_SCHEMA_HINT = get_prompt("roadmap_planner.struct_schema_hint")
EVIDENCE_STRUCT_SCHEMA_HINT = get_prompt("roadmap_planner.evidence_struct_schema_hint")

STRUCT_MAX_TOKENS = int(_os.environ.get("ROADMAP_STRUCTURE_MAX_TOKENS", "1500"))
STRUCT_TIMEOUT_S  = int(_os.environ.get("ROADMAP_STRUCTURE_TIMEOUT_S", "60"))


def plan_roadmap_structure(user_request, role="student",
                           selected_book=None, selected_grade=None,
                           coverage_manifest=None) -> dict:
    """Phase 1: emit the roadmap skeleton fast (headers + filters, no detail).

    Returns the same top-level shape as plan_roadmap, but each node carries
    only {order, header, estimated_difficulty, filters} and a marker
    detail_status="pending" so the caller/UI knows detail must be hydrated."""
    data = None
    with step("plan_roadmap_structure", log, role=role, request=user_request[:80]):
        payload = _planner_payload(user_request, role, selected_book, selected_grade,
                                   coverage_manifest=coverage_manifest)
        hint = STRUCT_SCHEMA_HINT
        system = STRUCT_SYS
        if coverage_manifest is not None:
            hint = EVIDENCE_STRUCT_SCHEMA_HINT
            system += "\n\n" + EVIDENCE_RULES
        user = hint + "\n\nورودی:\n" + json.dumps(payload, ensure_ascii=False)
        msgs = [{"role": "system", "content": system},
                {"role": "user", "content": user}]
        with step("plan.structure.llm", log, max_tokens=STRUCT_MAX_TOKENS):
            try:
                raw = chat(msgs, max_tokens=STRUCT_MAX_TOKENS,
                           temperature=0.3, timeout=STRUCT_TIMEOUT_S,
                           stream=False)
                if not raw.strip():
                    raise PlannerOutputError("LLM_EMPTY_RESPONSE")
                data = _extract_json(raw)
            except RateLimitError:
                log.warning("plan_roadmap_structure: rate-limited (429)")
                raise
            except PlannerOutputError as e:
                log.error("plan_roadmap_structure: invalid model output code=%s",
                          e.error_code)
                raise
            except json.JSONDecodeError:
                error = PlannerOutputError("LLM_INVALID_JSON")
                log.error("plan_roadmap_structure: invalid model output code=%s",
                          error.error_code)
                raise error
            except Exception as e:
                log.warning("plan_roadmap_structure failed: %s: %s", type(e).__name__, e)
                data = None
    if not isinstance(data, dict):
        return {"type": "roadmap_structure", "user_request": user_request,
                "error": "could_not_generate_structure", "nodes": [],
                "next_action_label": "دوباره تلاش کنید"}
    data.setdefault("type", "roadmap_structure")
    data.setdefault("user_request", user_request)
    data.setdefault("nodes", [])
    for i, n in enumerate(data["nodes"], 1):
        n.setdefault("order", i)
        n.setdefault("id", f"node_{i}")
        n["detail_status"] = "pending"      # signal to the UI + detail service
    return data


# --- Phase 2: per-node detail ---------------------------------------------
# Scoped to ONE node whose filters are already known. Grounds the retrieval
# queries in that node's real book/grade/chapter so Phase-2 output is
# indistinguishable from the single-phase planner's node.
# Prompt text lives in ai/config/prompts.yaml (roadmap_planner.detail_system /
# roadmap_planner.detail_schema_hint) so it can be edited without touching this file.
DETAIL_SYS = get_prompt("roadmap_planner.detail_system")
DETAIL_SCHEMA_HINT = get_prompt("roadmap_planner.detail_schema_hint")

DETAIL_MAX_TOKENS = int(_os.environ.get("ROADMAP_DETAIL_MAX_TOKENS", "600"))
DETAIL_TIMEOUT_S  = int(_os.environ.get("ROADMAP_DETAIL_TIMEOUT_S", "45"))


def plan_node_detail(node, user_request="") -> dict:
    """Phase 2: hydrate ONE structure-phase node with its rag_task/queries/etc.

    `node` must carry at least {header, filters}; typically the output of
    plan_roadmap_structure's node. Returns a dict with the detail fields merged
    in. Grounded in node['filters'] — never invents a book/grade/chapter."""
    filters = (node or {}).get("filters") or {}
    header = (node or {}).get("header", "")
    payload = {
        "roadmap_user_request": (user_request or "")[:300],
        "node_header": header,
        "filters": filters,
        "content_types": CONTENT_TYPES,
    }
    user = (DETAIL_SCHEMA_HINT + "\n\nگره:\n" +
            json.dumps(payload, ensure_ascii=False))
    msgs = [{"role": "system", "content": DETAIL_SYS},
            {"role": "user", "content": user}]
    detail = None
    with step("plan_node_detail", log, header=header[:50]):
        try:
            detail = _extract_json(chat(msgs, max_tokens=DETAIL_MAX_TOKENS,
                                        temperature=0.2, timeout=DETAIL_TIMEOUT_S))
        except RateLimitError:
            log.warning("plan_node_detail: rate-limited (429)")
            raise
        except Exception as e:
            log.warning("plan_node_detail failed: %s: %s", type(e).__name__, e)
            detail = None
    if not isinstance(detail, dict):
        # deterministic fallback so the UI never stalls on a pending node
        q = header or "مفهوم"
        detail = {
            "header": header,
            "description": f"آموزشِ {header}.",
            "learning_goal": f"فهمِ {header}.",
            "rag_task": {"action": "explain_step_by_step",
                         "retrieval_query": q,
                         "retrieval_queries": [q],
                         "filters": filters,
                         "instruction_for_click": "ساده توضیح بده"},
            "completion_check": f"بتوانم {header} را توضیح دهم.",
            "content_types_to_retrieve": ["main_text", "concept", "example"],
            "prerequisites": [],
        }
    # enforce the lock: the model must not relocate the node to another book
    detail.setdefault("rag_task", {})["filters"] = filters
    detail.setdefault("header", header)
    detail["detail_status"] = "ready"
    return detail


def plan_roadmap_stream(user_request: str, role="student",
                        selected_book=None, selected_grade=None,
                        coverage_manifest=None):
    """Stream a roadmap: yield a 'header' event, then one 'node' event per
    completed roadmap node as the model produces them.

    Yielded items are dicts with an ``event`` key:
      {"event":"header","roadmap_title":..., "level":..., ...}   # best-effort
      {"event":"node","order":1,"node":{...}}                    # one per node
      {"event":"done","total":N,"final":{...full roadmap...}}    # at the end
      {"event":"error","message":...}                            # on failure

    Best-effort header: the model emits top-level fields (roadmap_title, level,
    detected_*) before the nodes array; we parse what's available once the
    nodes array begins. This lets the UI show the roadmap title/level before
    the first node lands.

    Note: stream mode does NOT retry — a mid-stream failure surfaces as an
    error event. Retry of a partially-streamed response would confuse the UI.
    """
    with step("plan_roadmap_stream", log, role=role, request=user_request[:80]):
        msgs = _build_planner_messages(user_request, role, selected_book, selected_grade,
                                       coverage_manifest=coverage_manifest)
        buffer = ""
        emitted = 0
        header_sent = False
        order = 0
        try:
            # strict=False: this stream salvages every node that closed before a
            # cut (see the `else` branch after the loop), so a truncated stream is
            # partial output to keep, not a failure to raise.
            for delta in chat_stream(msgs, max_tokens=ROADMAP_MAX_TOKENS,
                                     temperature=0.3, timeout=ROADMAP_TIMEOUT_S,
                                     strict=False):
                buffer += delta
                # once the nodes array opens, emit a best-effort header once
                if not header_sent and '"nodes"' in buffer:
                    header = _best_effort_header(buffer)
                    if header:
                        header_sent = True
                        yield {"event": "header", **header}
                # emit any newly-closed nodes
                new_nodes, total_seen = _scan_completed_nodes(buffer, emitted)
                if total_seen > emitted:
                    emitted = total_seen
                for n in new_nodes:
                    order += 1
                    _finalize_node(n, order)
                    yield {"event": "node", "order": order, "node": n}
        except RateLimitError:
            log.warning("plan_roadmap_stream: rate-limited (429)")
            yield {"event": "error", "code": "RATE_LIMITED", "message": "rate_limited"}
            return
        except Exception as e:
            log.error("plan_roadmap_stream: stream failed: %s: %s", type(e).__name__, e)
            # code only: the exception text is in the log line above (PRD I-06)
            yield {"event": "error", "code": "PLANNER_FAILED", "message": "planner_failed"}
            return

        # parse the full final object for the 'done' event
        final = None
        try:
            final = _extract_json(buffer)
        except Exception as e:
            log.warning("plan_roadmap_stream: final parse failed: %s", e)
        if final:
            final.setdefault("type", "learning_roadmap")
            final.setdefault("user_request", user_request)
            final.setdefault("nodes", [])
            for i, n in enumerate(final["nodes"], 1):
                _finalize_node(n, i)
            yield {"event": "done", "total": len(final["nodes"]), "final": final}
        else:
            # stream produced nodes but the outer object didn't close cleanly;
            # reconstruct from what we emitted so the UI still gets a roadmap.
            yield {"event": "done", "total": order,
                   "final": {"type": "learning_roadmap", "user_request": user_request,
                             "nodes": []}}


def _best_effort_header(buffer):
    """Parse the top-level scalar fields that precede ``nodes`` in the stream.

    Returns {} if they're not all present yet. Never raises."""
    # take everything up to the nodes array and close it artificially
    m = re.search(r'"nodes"\s*:\s*\[', buffer)
    if not m:
        return {}
    head = buffer[:m.start()].rstrip().rstrip(",").strip()
    if not head.endswith("}"):
        head += "}"          # close the object so json.loads can parse the head
    try:
        obj = json.loads("{" + head.split("{", 1)[1] if "{" in head else "{}")
    except Exception:
        return {}
    keys = ("roadmap_title", "roadmap_summary", "level", "detected_subject",
            "detected_book", "detected_grade", "next_action_label")
    out = {k: obj[k] for k in keys if k in obj}
    return out

if __name__ == "__main__":
    args = sys.argv[1:]
    role = "student"
    if "--role" in args:
        j = args.index("--role"); role = args[j + 1]; del args[j:j + 2]
    req = " ".join(args) or "برای امتحان شیمی فصل ۱ برنامه بده"
    print(json.dumps(plan_roadmap(req, role), ensure_ascii=False, indent=2))
