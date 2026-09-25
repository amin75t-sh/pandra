#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PRD I-06: provider/exception detail goes to the log, never into a response.

`llm_error(...)` and `retriever_error(...)` used to put their argument — usually
`f"...: {e}"` — straight into the JSON body a learner's app renders. The argument
is now diagnostic detail: logged, and replaced in the response by fixed copy.
"""
import logging

from backend.app.errors import llm_error, retriever_error

SECRET = "sk-live-9f3 at gpu-node-7.internal"


def test_llm_error_logs_the_detail_and_shows_fixed_copy(caplog):
    with caplog.at_level(logging.WARNING):
        err = llm_error(f"planner provider unreachable: {SECRET}")
    assert err.code == "LLM_PROVIDER_ERROR" and err.status_code == 502
    assert SECRET not in err.message
    assert SECRET in caplog.text


def test_retriever_error_logs_the_detail_and_shows_fixed_copy(caplog):
    with caplog.at_level(logging.WARNING):
        err = retriever_error(f"retriever unreachable: {SECRET}")
    assert err.code == "RETRIEVER_UNAVAILABLE" and err.status_code == 503
    assert SECRET not in err.message
    assert SECRET in caplog.text


def test_a_caller_can_still_choose_the_user_copy():
    err = llm_error(f"vision: {SECRET}", user_message="خواندن تصویر ناموفق بود.")
    assert err.message == "خواندن تصویر ناموفق بود."
