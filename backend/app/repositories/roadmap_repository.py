#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Storage layer for roadmaps, nodes, lessons, and RAG context snapshots."""
from typing import Optional, List
from sqlalchemy import select
from sqlalchemy.orm import Session
from backend.app.models.roadmaps import (
    Roadmap, RoadmapNode, RoadmapItemLesson, RoadmapItemQuiz,
    RoadmapRagContextSnapshot)

class RoadmapRepository:
    def __init__(self, db: Session):
        self.db = db

    # ---- roadmap + nodes ----------------------------------------------------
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
        )
        self.db.add(rm)
        self.db.flush()  # assign rm.id
        for n in planner.get("nodes", []):
            self.db.add(RoadmapNode(
                roadmap_id=rm.id,
                node_key=str(n.get("id") or f"node_{n.get('order')}"),
                order=int(n.get("order", 0)),
                header=n.get("header", ""),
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

    def get_owned_roadmap(self, roadmap_id: str, user_id: str) -> Optional[Roadmap]:
        stmt = select(Roadmap).where(Roadmap.id == roadmap_id, Roadmap.user_id == user_id)
        return self.db.scalars(stmt).first()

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
    def get_lesson(self, roadmap_id: str, node_id: str) -> Optional[RoadmapItemLesson]:
        stmt = (select(RoadmapItemLesson)
                .where(RoadmapItemLesson.roadmap_id == roadmap_id,
                       RoadmapItemLesson.roadmap_node_id == node_id)
                .order_by(RoadmapItemLesson.created_at.desc()))
        return self.db.scalars(stmt).first()

    def save_lesson(self, *, roadmap_id: str, node_id: str, lesson: dict,
                    existing: Optional[RoadmapItemLesson] = None) -> RoadmapItemLesson:
        target = existing or RoadmapItemLesson(roadmap_id=roadmap_id, roadmap_node_id=node_id)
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
        if existing is None:
            self.db.add(target)
        self.db.commit()
        self.db.refresh(target)
        return target

    # ---- quizzes ------------------------------------------------------------
    def get_quiz(self, roadmap_id: str, node_id: str) -> Optional[RoadmapItemQuiz]:
        stmt = (select(RoadmapItemQuiz)
                .where(RoadmapItemQuiz.roadmap_id == roadmap_id,
                       RoadmapItemQuiz.roadmap_node_id == node_id)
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
        refs = []
        for c in rag_context.get("chunks", []):
            ref = {"chunk_id": c.get("chunk_id"), "page_start": c.get("page_start"),
                   "page_end": c.get("page_end"), "chapter": c.get("chapter"),
                   "type": c.get("type"), "score": c.get("score")}
            if store_text:
                ref["text"] = c.get("text")
            refs.append(ref)
        snap = RoadmapRagContextSnapshot(
            lesson_id=lesson_id, roadmap_id=roadmap_id, roadmap_node_id=node_id,
            retrieval_status=rag_context.get("retrieval_status", "insufficient"),
            retrieval_method=rag_context.get("retrieval_method", ""),
            queries_used=rag_context.get("queries_used", []),
            filters_used=rag_context.get("filters_used", {}),
            chunk_refs=refs,
            scores=[c.get("score") for c in rag_context.get("chunks", [])],
        )
        self.db.add(snap)
        self.db.commit()
        self.db.refresh(snap)
        return snap
