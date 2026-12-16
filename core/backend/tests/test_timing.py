"""Tests for the Start capture timing logs.

Module: test_timing
Purpose: StepTimer's log line, the Start line from SessionService, and the
    per-request lines from NodeClient.
Owner: core
"""

import logging

import pytest
from app.timing import StepTimer, configure_app_logging
from tests.test_session_dut import build, setup_session


def test_step_timer_logs_total_and_each_step(caplog):
    caplog.set_level(logging.INFO, logger="test.timing")
    timer = StepTimer(logging.getLogger("test.timing"), "demo", session_id="S-1")
    timer.step("first")
    timer.step("second")
    timer.log()
    line = caplog.records[-1].getMessage()
    assert line.startswith("demo session_id=S-1 ok in ")
    assert "first " in line and "second " in line and line.endswith(" ms")


def test_step_timer_without_steps(caplog):
    caplog.set_level(logging.INFO, logger="test.timing")
    StepTimer(logging.getLogger("test.timing"), "demo").log("failed")
    assert caplog.records[-1].getMessage().endswith(": -")


def test_start_logs_each_step_and_each_node_request(caplog):
    client, _, _ = build()
    session = setup_session(client)
    caplog.set_level(logging.INFO, logger="app")
    response = client.post(f"/sessions/{session['session_id']}/start")
    assert response.status_code == 200, response.text

    messages = [r.getMessage() for r in caplog.records]
    start = [m for m in messages if m.startswith("session_start ")]
    assert len(start) == 1
    assert f"session_id={session['session_id']} ok in" in start[0]
    for step in ("lock_wait", "load", "send_session", "start_nodes", "save"):
        assert step in start[0]
    requests = [m for m in messages if m.startswith("node_request ")]
    assert sorted(m.split()[1] for m in requests) == ["node_id=pi-a", "node_id=pi-b"]
    assert all("/capture/start HTTP 200 in" in m for m in requests)


def test_refused_start_is_logged_as_failed(caplog):
    client, _, _ = build()
    caplog.set_level(logging.INFO, logger="app")
    assert client.post("/sessions/S-missing/start").status_code == 404
    start = [
        r.getMessage()
        for r in caplog.records
        if r.getMessage().startswith("session_start ")
    ]
    assert start and "session_id=S-missing failed in" in start[0]


@pytest.fixture
def clean_logger():
    logger = logging.getLogger("test.configured")
    yield logger
    logger.handlers.clear()
    logger.propagate = True
    logger.setLevel(logging.NOTSET)


def test_configure_app_logging_adds_one_handler(clean_logger, monkeypatch):
    monkeypatch.setenv("WIRESPLOIT_LOG_LEVEL", "debug")
    configure_app_logging("test.configured")
    configure_app_logging("test.configured")
    assert len(clean_logger.handlers) == 1
    assert clean_logger.level == logging.DEBUG
    assert clean_logger.propagate is False
