"""Stable application boundary for web UI and evaluation."""
from dataclasses import replace
from knowledge.retrieval import retrieve
from knowledge.web_search import queue_for_review, search_web
from .prompts import select_prompt
from .answer_builder import build_answer


def answer_question(question, user=None, allow_web=True):
    plan = select_prompt(question)
    retrieved = retrieve(question)
    if not retrieved and allow_web:
        # Only when our own sources have nothing: answer from the web, labeled
        # as unreviewed, and queue the cited pages for staff to check.
        found = search_web(question)
        answer = build_answer(question, found, plan) if found else None
        if answer and answer.sources:
            queue_for_review(found, {source.external_id for source in answer.sources})
            return replace(answer, from_web=True)
    return build_answer(question, retrieved, plan)
