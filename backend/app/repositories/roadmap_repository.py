#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Storage layer for roadmaps, nodes, lessons, and RAG context snapshots."""
from typing import Optional, List
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from backend.app.models.roadmaps import (
    Roadmap, RoadmapNode, RoadmapItemLesson, RoadmapItemQuiz,
    RoadmapRagContextSnapshot, RoadmapCoverageSnapshot, RoadmapReplacement)
from backend.app.models.tutor import TutorMessage
from backend.app.schemas.roadmap_coverage import CoverageManifest

class RoadmapRepository:
    def __init__(self, db: Session):
        self.db = db

    # ---- roadmap + nodes ----------------------------------------------------
    def create_evidence_roadmap(self, *, req, structure: dict,
                                manifest: CoverageManifest,
                                replacement: Optional[RoadmapReplacement] = None) -> Roadmap:
        """Persist one validated roadmap and its immutable evidence in one commit."""
        groups_by_id = {group.id: group for group in manifest.evidence_groups}
        anchors_by_id = {anchor.chunk_id: anchor for anchor in manifest.anchors}
        resolved_nodes = []
        for node in structure.get("nodes", []):
            group_ids = list(dict.fromkeys(node.get("evidence_group_ids") or []))
            unknown = [group_id for group_id in group_ids if group_id not in groups_by_id]
            if unknown:
                raise ValueError(f"unknown evidence group: {unknown[0]}")
            if not group_ids:
                raise ValueError("roadmap node has no evidence group")
            groups = [groups_by_id[group_id] for group_id in group_ids]
            chunk_ids = []
            for group in groups:
                for chunk_id in group.chunk_ids:
                    if chunk_id not in anchors_by_id:
                        raise ValueError(f"evidence group references unknown chunk: {chunk_id}")
                    if chunk_id not in chunk_ids:
                        chunk_ids.append(chunk_id)
            anchors = [anchors_by_id[chunk_id] for chunk_id in chunk_ids]
            scope = {
                "subject": manifest.subject,
                "book_ids": sorted({anchor.book_id for anchor in anchors}),
                "books": sorted({anchor.book for anchor in anchors}),
                "grades": sorted({anchor.grade for anchor in anchors if anchor.grade}),
                "chapters": sorted({anchor.chapter for anchor in anchors if anchor.chapter}),
            }
            resolved_nodes.append((node, group_ids, groups, chunk_ids, scope))

        scope = structure.get("detected_scope") or {}
        roadmap = Roadmap(
            user_id=getattr(req, "user_id", None),
            session_id=getattr(req, "session_id", None),
            user_request=req.user_request,
            role=getattr(req, "role", "student"),
            selected_book=getattr(req, "selected_book", None),
            selected_grade=getattr(req, "selected_grade", None),
            detected_subject=structure.get("detected_subject") or manifest.subject,
            detected_book=structure.get("detected_book"),
            detected_grade=structure.get("detected_grade"),
            detected_chapter=scope.get("chapter"),
            detected_lesson=scope.get("lesson"),
            detected_topic=scope.get("topic") or manifest.requested_topic,
            roadmap_title=structure.get("roadmap_title", ""),
            roadmap_summary=structure.get("roadmap_summary", ""),
            level=structure.get("level", "beginner"),
            next_action_label=structure.get("next_action_label"),
            raw_llm_output=structure,
            primary_scope=getattr(req, "_primary_scope", None),
        )
        try:
            self.db.add(roadmap)
            self.db.flush()
            self.db.add(RoadmapCoverageSnapshot(
                roadmap_id=roadmap.id,
                subject=manifest.subject,
                requested_topic=manifest.requested_topic,
                manifest_json=manifest.model_dump(mode="json"),
                retrieval_method=manifest.retrieval_method,
                coverage_version=manifest.version,
            ))
            for node, group_ids, groups, chunk_ids, source_scope in resolved_nodes:
                filters = {"subject": manifest.subject}
                rag_task = node.get("rag_task") or {"filters": filters}
                self.db.add(RoadmapNode(
                    roadmap_id=roadmap.id,
                    node_key=str(node.get("id") or f"node_{node.get('order')}"),
                    order=int(node.get("order", 0)),
                    header=node.get("header", ""),
                    display_title=node.get("display_title", ""),
                    description=node.get("description", ""),
                    learning_goal=node.get("learning_goal", ""),
                    prerequisites=node.get("prerequisites", []),
                    estimated_difficulty=node.get("estimated_difficulty", "medium"),
                    content_types_to_retrieve=node.get("content_types_to_retrieve", []),
                    rag_task=rag_task,
                    completion_check=node.get("completion_check", ""),
                    detail_status=node.get(
                        "detail_status",
                        "pending" if structure.get("type") == "roadmap_structure" else "ready",
                    ),
                    canonical_topic=node.get("canonical_topic") or groups[0].canonical_topic,
                    evidence_group_ids=group_ids,
                    source_chunk_ids=chunk_ids,
                    source_scope=source_scope,
                    coverage_score=min(group.coverage_score for group in groups),
                    coverage_status=(
                        "partial" if any(group.coverage_status == "partial" for group in groups)
                        else "supported"
                    ),
                    coverage_version=manifest.version,
                ))
            if replacement is not None:
                replacement.replacement_roadmap_id = roadmap.id
                replacement.status = "completed"
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        self.db.refresh(roadmap)
        return roadmap

    def create_roadmap(self, *, req, planner: dict) -> Roadmap:
        scope = planner.get("detected_scope") or {}
        rm = Roadmap(
            user_id=getattr(req, "user_id", None),
            session_id=getattr(req, "session_id", None),
            user_request=req.user_request,
            role=req.role,
            selected_book=req.selected_book,
            selected_grade=req.selected_grade,
            detected_subject=planner.get("detected_subject"),
            detected_book=planner.get("detected_book"),
            detected_grade=planner.get("detected_grade"),
            detected_chapter=scope.get("chapter"),
            detected_lesson=scope.get("lesson"),
            detected_topic=scope.get("topic"),
            roadmap_title=planner.get("roadmap_title", ""),
            roadmap_summary=planner.get("roadmap_summary", ""),
            level=planner.get("level", "beginner"),
            next_action_label=planner.get("next_action_label"),
            raw_llm_output=planner,
            primary_scope=getattr(req, "_primary_scope", None),
        )
        self.db.add(rm)
        self.db.flush()  # assign rm.id
        for n in planner.get("nodes", []):
            self.db.add(RoadmapNode(
                roadmap_id=rm.id,
                node_key=str(n.get("id") or f"node_{n.get('order')}"),
                order=int(n.get("order", 0)),
                header=n.get("header", ""),
                display_title=n.get("display_title", ""),
                description=n.get("description", ""),
                learning_goal=n.get("learning_goal", ""),
                prerequisites=n.get("prerequisites", []),
                estimated_difficulty=n.get("estimated_difficulty", "medium"),
                content_types_to_retrieve=n.get("content_types_to_retrieve", []),
                rag_task=n.get("rag_task", {}),
                completion_check=n.get("completion_check", ""),
            ))
        self.db.commit()
        self.db.refresh(rm)
        return rm

    def create_roadmap_from_structure(self, *, req, structure: dict) -> Roadmap:
        """Persist a Phase-1 structure-only roadmap. Nodes are stored with
        detail_status='pending' and carry only header + filters; the detail
        fields (rag_task/queries/learning_goal/description) are filled later by
        hydrate_node_detail()."""
        scope = structure.get("detected_scope") or {}
        rm = Roadmap(
            user_id=getattr(req, "user_id", None),
            session_id=getattr(req, "session_id", None),
            user_request=req.user_request,
            role=req.role,
            selected_book=req.selected_book,
            selected_grade=req.selected_grade,
            detected_subject=structure.get("detected_subject"),
            detected_book=structure.get("detected_book"),
            detected_grade=structure.get("detected_grade"),
            detected_chapter=scope.get("chapter"),
            detected_lesson=scope.get("lesson"),
            detected_topic=scope.get("topic"),
            roadmap_title=structure.get("roadmap_title", ""),
            roadmap_summary=structure.get("roadmap_summary", ""),
            level=structure.get("level", "beginner"),
            next_action_label=structure.get("next_action_label"),
            raw_llm_output=structure,
            primary_scope=getattr(req, "_primary_scope", None),
        )
        self.db.add(rm)
        self.db.flush()
        for n in structure.get("nodes", []):
            filters = n.get("filters") or {}
            self.db.add(RoadmapNode(
                roadmap_id=rm.id,
                node_key=str(n.get("id") or f"node_{n.get('order')}"),
                order=int(n.get("order", 0)),
                header=n.get("header", ""),
                display_title=n.get("display_title", ""),
                estimated_difficulty=n.get("estimated_difficulty", "medium"),
                # store filters inside rag_task so hydrate_node_detail + the
                # RAG layer can read them from one place before hydration.
                rag_task={"filters": filters},
                detail_status="pending",
            ))
        self.db.commit()
        self.db.refresh(rm)
        return rm

    def hydrate_node_detail(self, node: RoadmapNode, detail: dict) -> RoadmapNode:
        """Fill in a pending node's detail fields and flip detail_status to
        ready. `detail` is the output of ai.rag.roadmap_planner.plan_node_detail."""
        prior_filters = (node.rag_task or {}).get("filters") or {}
        node.description = detail.get("description", "")
        node.learning_goal = detail.get("learning_goal", "")
        node.rag_task = detail.get("rag_task") or {"filters": prior_filters}
        # preserve the locked filters even if the detail dict dropped them
        node.rag_task.setdefault("filters", prior_filters)
        node.completion_check = detail.get("completion_check", "")
        node.content_types_to_retrieve = detail.get("content_types_to_retrieve", [])
        node.prerequisites = detail.get("prerequisites", [])
        node.detail_status = "ready"
        self.db.commit()
        self.db.refresh(node)
        return node

    def get_roadmap(self, roadmap_id: str) -> Optional[Roadmap]:
        return self.db.get(Roadmap, roadmap_id)

    def get_coverage_snapshot(self, roadmap_id: str) -> Optional[RoadmapCoverageSnapshot]:
        stmt = select(RoadmapCoverageSnapshot).where(
            RoadmapCoverageSnapshot.roadmap_id == roadmap_id)
        return self.db.scalars(stmt).first()

    def get_replacement(self, legacy_roadmap_id: str) -> Optional[RoadmapReplacement]:
        stmt = select(RoadmapReplacement).where(
            RoadmapReplacement.legacy_roadmap_id == legacy_roadmap_id)
        return self.db.scalars(stmt).first()

    def claim_rebuild(self, legacy_roadmap_id: str) -> tuple[RoadmapReplacement, bool]:
        replacement = self.get_replacement(legacy_roadmap_id)
        if replacement is not None:
            if replacement.status in {"pending", "completed"}:
                return replacement, False
            replacement.status = "pending"
            replacement.error_code = None
            self.db.commit()
            self.db.refresh(replacement)
            return replacement, True
        replacement = RoadmapReplacement(
            legacy_roadmap_id=legacy_roadmap_id, status="pending")
        try:
            self.db.add(replacement)
            self.db.commit()
            self.db.refresh(replacement)
            return replacement, True
        except IntegrityError:
            self.db.rollback()
            raced = self.get_replacement(legacy_roadmap_id)
            if raced is None:
                raise
            return raced, False

    def mark_rebuild_failed(self, legacy_roadmap_id: str, error_code: str) -> None:
        replacement = self.get_replacement(legacy_roadmap_id)
        if replacement is None:
            return
        replacement.status = "failed"
        replacement.error_code = error_code
        replacement.replacement_roadmap_id = None
        self.db.commit()

    def roadmap_needs_rebuild(self, roadmap: Roadmap) -> bool:
        if not roadmap.nodes:
            return False
        return self.get_coverage_snapshot(roadmap.id) is None or any(
            node.coverage_version != 1 or not node.source_chunk_ids
            for node in roadmap.nodes
        )

    def get_owned_roadmap(self, roadmap_id: str, user_id: str) -> Optional[Roadmap]:
        stmt = select(Roadmap).where(Roadmap.id == roadmap_id, Roadmap.user_id == user_id)
        return self.db.scalars(stmt).first()

    def delete_roadmap(self, roadmap: Roadmap) -> None:
        """Delete a roadmap and everything hanging off it.

        The child tables declare ``ondelete="CASCADE"``, but SQLite only honours
        that with ``PRAGMA foreign_keys=ON``, which this app never sets — so the
        rows are removed explicitly here rather than left orphaned. Deliberately
        NOT deleted: ``quiz_results`` rows, which are the learner's own history
        (XP, the «دقت آزمون» profile stat) and outlive the roadmap they came from.
        """
        roadmap_id = roadmap.id
        for model in (RoadmapRagContextSnapshot, RoadmapCoverageSnapshot,
                      RoadmapItemQuiz, RoadmapItemLesson, RoadmapNode):
            self.db.query(model).filter(model.roadmap_id == roadmap_id).delete(
                synchronize_session=False)
        # rebuild bookkeeping points at the roadmap from either side
        self.db.query(RoadmapReplacement).filter(
            (RoadmapReplacement.legacy_roadmap_id == roadmap_id)
            | (RoadmapReplacement.replacement_roadmap_id == roadmap_id)
        ).delete(synchronize_session=False)
        # a tutor suggestion card must stop offering «مشاهده» for a dead roadmap
        self.db.query(TutorMessage).filter(
            TutorMessage.linked_roadmap_id == roadmap_id
        ).update({TutorMessage.linked_roadmap_id: None}, synchronize_session=False)
        self.db.delete(roadmap)
        self.db.commit()

    def get_node(self, roadmap_id: str, node_id: str) -> Optional[RoadmapNode]:
        node = self.db.get(RoadmapNode, node_id)
        if node and node.roadmap_id == roadmap_id:
            return node
        # allow lookup by the stable node_key too
        if node is None:
            stmt = select(RoadmapNode).where(
                RoadmapNode.roadmap_id == roadmap_id, RoadmapNode.node_key == node_id)
            return self.db.scalars(stmt).first()
        return None

    def get_owned_node(self, roadmap_id: str, node_id: str, user_id: str) -> Optional[RoadmapNode]:
        stmt = (select(RoadmapNode).join(Roadmap)
                .where(RoadmapNode.roadmap_id == roadmap_id, RoadmapNode.id == node_id,
                       Roadmap.user_id == user_id))
        node = self.db.scalars(stmt).first()
        if node is not None:
            return node
        # allow lookup by the stable node_key too
        stmt = (select(RoadmapNode).join(Roadmap)
                .where(RoadmapNode.roadmap_id == roadmap_id, RoadmapNode.node_key == node_id,
                       Roadmap.user_id == user_id))
        return self.db.scalars(stmt).first()

    def get_node_by_id(self, node_id: str) -> Optional[RoadmapNode]:
        """Node lookup by id alone — for callers (e.g. the daily challenge
        generator) that only have the node id, not its roadmap id."""
        return self.db.get(RoadmapNode, node_id)

    def list_roadmaps(self, *, session_id=None, user_id=None, selected_book=None,
                      selected_grade=None, limit=20, offset=0) -> List[Roadmap]:
        stmt = select(Roadmap)
        if session_id: stmt = stmt.where(Roadmap.session_id == session_id)
        if user_id: stmt = stmt.where(Roadmap.user_id == user_id)
        if selected_book: stmt = stmt.where(Roadmap.selected_book == selected_book)
        if selected_grade: stmt = stmt.where(Roadmap.selected_grade == selected_grade)
        stmt = stmt.order_by(Roadmap.created_at.desc()).limit(limit).offset(offset)
        return list(self.db.scalars(stmt).all())

    # ---- lessons ------------------------------------------------------------
    def node_ids_with_lessons(self, roadmap_id: str) -> set:
        """Nodes of this roadmap whose lesson has been generated (opened)."""
        rows = self.db.execute(
            select(RoadmapItemLesson.roadmap_node_id)
            .where(RoadmapItemLesson.roadmap_id == roadmap_id)).scalars()
        return set(rows)

    def node_ids_with_quizzes(self, roadmap_id: str) -> set:
        """Nodes of this roadmap whose quiz has been generated."""
        rows = self.db.execute(
            select(RoadmapItemQuiz.roadmap_node_id)
            .where(RoadmapItemQuiz.roadmap_id == roadmap_id)).scalars()
        return set(rows)

    def get_lesson(self, roadmap_id: str, node_id: str) -> Optional[RoadmapItemLesson]:
        stmt = (select(RoadmapItemLesson)
                .where(RoadmapItemLesson.roadmap_id == roadmap_id,
                       RoadmapItemLesson.roadmap_node_id == node_id)
                .order_by(RoadmapItemLesson.created_at.desc()))
        return self.db.scalars(stmt).first()

    def save_lesson(self, *, roadmap_id: str, node_id: str, lesson: dict,
                    existing: Optional[RoadmapItemLesson] = None) -> RoadmapItemLesson:
        target = existing or RoadmapItemLesson(roadmap_id=roadmap_id, roadmap_node_id=node_id)
        self._populate_lesson(target, lesson)
        if existing is None:
            self.db.add(target)
        self.db.commit()
        self.db.refresh(target)
        return target

    @staticmethod
    def _populate_lesson(target: RoadmapItemLesson, lesson: dict) -> None:
        target.title = lesson.get("title", "")
        target.student_level = lesson.get("student_level", "beginner")
        target.short_intro = lesson.get("short_intro", "")
        target.lesson_steps = lesson.get("lesson_steps", [])
        target.formula_box = lesson.get("formula_box")
        target.worked_example = lesson.get("worked_example")
        target.common_mistakes = lesson.get("common_mistakes", [])
        target.quick_check = lesson.get("quick_check")
        target.sources = lesson.get("sources", [])
        target.evidence_map = lesson.get("evidence_map", [])
        target.next_action = lesson.get("next_action")
        target.context_status = lesson.get("context_status", "insufficient")
        target.grounding_status = lesson.get("grounding_status", "not_enough_rag_context")
        target.rag_context_request = lesson.get("rag_context_request")
        target.suggested_retrieval_queries = lesson.get("suggested_retrieval_queries", [])
        target.raw_llm_output = lesson

    # ---- quizzes ------------------------------------------------------------
    def get_quiz(self, roadmap_id: str, node_id: str) -> Optional[RoadmapItemQuiz]:
        stmt = (select(RoadmapItemQuiz)
                .where(RoadmapItemQuiz.roadmap_id == roadmap_id,
                       RoadmapItemQuiz.roadmap_node_id == node_id)
                .order_by(RoadmapItemQuiz.created_at.desc()))
        return self.db.scalars(stmt).first()

    def get_quiz_by_node(self, node_id: str) -> Optional[RoadmapItemQuiz]:
        """Quiz lookup by node id alone, same rationale as get_node_by_id."""
        stmt = (select(RoadmapItemQuiz)
                .where(RoadmapItemQuiz.roadmap_node_id == node_id)
                .order_by(RoadmapItemQuiz.created_at.desc()))
        return self.db.scalars(stmt).first()

    def save_quiz(self, *, roadmap_id: str, node_id: str, quiz: dict,
                  existing: Optional[RoadmapItemQuiz] = None) -> RoadmapItemQuiz:
        target = existing or RoadmapItemQuiz(roadmap_id=roadmap_id, roadmap_node_id=node_id)
        target.questions = quiz.get("questions", [])
        target.context_status = quiz.get("context_status", "insufficient")
        target.grounding_status = quiz.get("grounding_status", "not_enough_rag_context")
        target.suggested_retrieval_queries = quiz.get("suggested_retrieval_queries", [])
        target.raw_llm_output = quiz
        if existing is None:
            self.db.add(target)
        self.db.commit()
        self.db.refresh(target)
        return target

    # ---- rag context snapshot ----------------------------------------------
    def save_snapshot(self, *, roadmap_id: str, node_id: str, lesson_id: Optional[str],
                      rag_context: dict, store_text: bool) -> RoadmapRagContextSnapshot:
        snap = self._new_snapshot(
            roadmap_id=roadmap_id, node_id=node_id, lesson_id=lesson_id,
            rag_context=rag_context, store_text=store_text)
        self.db.add(snap)
        self.db.commit()
        self.db.refresh(snap)
        return snap

    @staticmethod
    def _new_snapshot(*, roadmap_id: str, node_id: str, lesson_id: Optional[str],
                      rag_context: dict, store_text: bool) -> RoadmapRagContextSnapshot:
        refs = []
        for c in rag_context.get("chunks", []):
            ref = {"chunk_id": c.get("chunk_id"), "page_start": c.get("page_start"),
                   "page_end": c.get("page_end"), "chapter": c.get("chapter"),
                   "type": c.get("type"), "score": c.get("score"),
                   "anchored": bool(c.get("anchored")),
                   "score_provenance": c.get("score_provenance") or {}}
            if store_text:
                ref["text"] = c.get("text")
            refs.append(ref)
        chunks = rag_context.get("chunks", [])
        anchor_ids = list(rag_context.get("anchor_chunk_ids") or [
            c.get("chunk_id") for c in chunks if c.get("anchored")])
        return RoadmapRagContextSnapshot(
            lesson_id=lesson_id, roadmap_id=roadmap_id, roadmap_node_id=node_id,
            retrieval_status=rag_context.get("retrieval_status", "insufficient"),
            retrieval_method=rag_context.get("retrieval_method", ""),
            queries_used=rag_context.get("queries_used", []),
            filters_used=rag_context.get("filters_used", {}),
            chunk_refs=refs,
            scores=[c.get("score") for c in chunks],
            anchor_chunk_ids=anchor_ids,
            appended_chunk_ids=[c.get("chunk_id") for c in chunks
                                if c.get("chunk_id") not in set(anchor_ids)],
            score_provenance=[c.get("score_provenance") or {} for c in chunks],
            coverage_version=int(rag_context.get("coverage_version") or 0),
        )

    def save_lesson_with_snapshot(
        self, *, roadmap_id: str, node_id: str, lesson: dict,
        rag_context: dict, store_text: bool,
        existing: Optional[RoadmapItemLesson] = None,
    ) -> tuple[RoadmapItemLesson, RoadmapRagContextSnapshot]:
        """Save lesson and its exact retrieval provenance in one transaction."""
        target = existing or RoadmapItemLesson(
            roadmap_id=roadmap_id, roadmap_node_id=node_id)
        self._populate_lesson(target, lesson)
        try:
            if existing is None:
                self.db.add(target)
            self.db.flush()
            snapshot = self._new_snapshot(
                roadmap_id=roadmap_id, node_id=node_id, lesson_id=target.id,
                rag_context=rag_context, store_text=store_text)
            self.db.add(snapshot)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        self.db.refresh(target)
        self.db.refresh(snapshot)
        return target, snapshot
