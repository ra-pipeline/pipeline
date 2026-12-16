"""Tests for persistent weblog failure records."""

from __future__ import annotations

import json
import shelve
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from pipeline.infrastructure import eventbus, timetracker
from pipeline.infrastructure.renderer import regression


@pytest.fixture
def tracker(tmp_path: Path) -> Iterator[timetracker.TaskTimeTracker]:
    """Subscribe an isolated tracker and release its event subscriptions."""
    instance = timetracker.TaskTimeTracker('test_context', str(tmp_path))
    try:
        yield instance
    finally:
        instance.unsubscribe()


def test_stage_failure_survives_rerender_and_tracker_recreation(
    tracker: timetracker.TaskTimeTracker, tmp_path: Path
) -> None:
    """Preserve stage failures after successful retries and context resumption."""
    for event_cls in (
        eventbus.WebLogStageRenderingStartedEvent,
        eventbus.WebLogStageRenderingAbnormalExitEvent,
        eventbus.WebLogStageRenderingStartedEvent,
        eventbus.WebLogStageRenderingCompleteEvent,
    ):
        eventbus.send_message(event_cls('test_context', 2))
    tracker.unsubscribe()
    resumed = timetracker.TaskTimeTracker('test_context', str(tmp_path))
    try:
        context = SimpleNamespace(name='test_context', output_dir=str(tmp_path))
        assert regression.weblog_rendering_failures(context) == [2]
        with shelve.open(tracker.db_path, 'r') as db:
            assert db['weblog'][2].state == 'complete'
    finally:
        resumed.unsubscribe()


def test_failures_are_context_scoped_and_unsubscribed(tracker: timetracker.TaskTimeTracker) -> None:
    """Ignore other contexts and stop recording after unsubscribe."""
    eventbus.send_message(eventbus.WebLogRenderingAbnormalExitEvent('other_context', 'renderer: other'))
    tracker.unsubscribe()
    eventbus.send_message(eventbus.WebLogRenderingAbnormalExitEvent('test_context', 'renderer: ignored'))
    with shelve.open(tracker.db_path) as db:
        assert 'weblog_renderer_failures' not in db


def test_failure_records_export_as_execution_states(tracker: timetracker.TaskTimeTracker) -> None:
    """Additional failure categories remain compatible with JSON timing export."""
    eventbus.send_message(eventbus.WebLogStageRenderingStartedEvent('test_context', 2))
    eventbus.send_message(eventbus.WebLogStageRenderingAbnormalExitEvent('test_context', 2))
    for source in ('renderer: test', 'generator: resource copying'):
        eventbus.send_message(eventbus.WebLogRenderingAbnormalExitEvent('test_context', source))
    with shelve.open(tracker.db_path) as db:
        db['tasks'] = {}
        db['results'] = {}
    tracker.export()
    exported = json.loads(Path(tracker.json_path).read_text())
    assert exported['weblog_stage_failures']['2']['seconds'] == 0
    assert exported['weblog_renderer_failures']['renderer: test']['seconds'] == 0
    assert exported['weblog_renderer_failures']['generator: resource copying']['seconds'] == 0


@pytest.mark.parametrize('error_type', [OSError, ValueError, RuntimeError])
@pytest.mark.parametrize('phase', ['open', 'close'])
def test_failure_record_database_errors_are_logged(
    tracker: timetracker.TaskTimeTracker,
    monkeypatch: pytest.MonkeyPatch,
    error_type: type[Exception],
    phase: str,
) -> None:
    """Keep persistence errors from escaping failure-event subscribers."""
    error = error_type('database failure')
    if phase == 'open':
        monkeypatch.setattr(timetracker.shelve, 'open', Mock(side_effect=error))
    else:
        shelf = MagicMock()
        shelf.__enter__.return_value = {}
        shelf.__exit__.side_effect = error
        monkeypatch.setattr(timetracker.shelve, 'open', Mock(return_value=shelf))
    log = Mock()
    monkeypatch.setattr(timetracker, 'LOG', log)

    eventbus.send_message(eventbus.WebLogRenderingAbnormalExitEvent('test_context', 'renderer: test'))

    log.exception.assert_called_once_with('Unable to record weblog rendering failure for %s', 'renderer: test')
