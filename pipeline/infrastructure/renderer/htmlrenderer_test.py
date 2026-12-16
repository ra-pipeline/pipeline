"""Tests for weblog rendering helpers and failure reporting."""

from __future__ import annotations

import shelve
from collections.abc import Iterator
from contextlib import nullcontext
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from pipeline.infrastructure import eventbus, timetracker
from pipeline.infrastructure.renderer import htmlrenderer, regression
from pipeline.infrastructure.renderer.htmlrenderer import format_correlation_bits


@pytest.mark.parametrize(
    'correlator_name, correlation_bits, expected',
    [
        ('ALMA_BASELINE', 'BITS_4x4', 'BITS_4x4'),
        ('ALMA_ACA', 'BITS_4x4', 'BITS_4x4'),
        ('ALMA_BASELINE', 'UNKNOWN', 'Unknown'),
        ('ALMA_ACA', 'UNKNOWN', 'Unknown'),
        ('ALMA_BASELINE', None, 'Unknown'),
        ('ALMA_ACA', None, 'BITS_4x4'),
        ('ALMA_BASELINE', '', 'Unknown'),
        ('ALMA_ACA', '', 'BITS_4x4'),
    ],
)
def test_format_correlation_bits(correlator_name: str, correlation_bits: str | None, expected: str) -> None:
    """Format known and missing correlator bit descriptions."""
    ms = SimpleNamespace(correlator_name=correlator_name)
    spw = SimpleNamespace(correlation_bits=correlation_bits)

    assert format_correlation_bits(ms, spw) == expected


@pytest.fixture
def rendering_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    """Isolate rendering and event tracking from CASA and external resources."""
    context = SimpleNamespace(name='test_context', output_dir=str(tmp_path), report_dir=str(tmp_path), results=[])
    tracker = timetracker.TaskTimeTracker(context.name, context.output_dir)
    monkeypatch.setattr(htmlrenderer.WebLogGenerator, 'copy_resources', Mock())
    monkeypatch.setattr(htmlrenderer.WebLogGenerator, 'renderers', [])
    try:
        yield context
    finally:
        tracker.unsubscribe()


def test_renderer_failure_survives_successful_pass(
    rendering_context: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Report a renderer failure, continue rendering, and retain it on later passes."""
    failed = SimpleNamespace(__name__='T2_1DetailsRenderer', render=Mock(side_effect=ValueError('test failure')))
    successful = SimpleNamespace(__name__='SuccessfulRenderer', render=Mock())
    monkeypatch.setattr(htmlrenderer.WebLogGenerator, 'renderers', [failed, successful])
    proxies = rendering_context.results

    htmlrenderer.WebLogGenerator.render(rendering_context)
    successful.render.assert_called_once_with(rendering_context)
    assert rendering_context.results is proxies
    assert regression.weblog_rendering_failures(rendering_context) == ['renderer: T2_1DetailsRenderer']

    failed.render.side_effect = None
    htmlrenderer.WebLogGenerator.render(rendering_context)
    assert regression.weblog_rendering_failures(rendering_context) == ['renderer: T2_1DetailsRenderer']


@pytest.mark.parametrize('phase', ['resource copying', 'result loading', 'index creation'])
def test_generator_failure_is_recorded_and_reraised(
    phase: str, rendering_context: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Retain setup and finalization failures while restoring the original results."""
    error = ValueError('test failure')
    if phase == 'resource copying':
        monkeypatch.setattr(htmlrenderer.WebLogGenerator, 'copy_resources', Mock(side_effect=error))
    elif phase == 'result loading':
        rendering_context.results = [
            SimpleNamespace(read=Mock(return_value=object())),
            SimpleNamespace(read=Mock(side_effect=error)),
        ]
    else:
        (tmp_path / htmlrenderer.T1_1Renderer.output_file).touch()
        monkeypatch.setattr(htmlrenderer.os, 'symlink', Mock(side_effect=error))
    proxies = rendering_context.results

    with pytest.raises(ValueError, match='test failure'):
        htmlrenderer.WebLogGenerator.render(rendering_context)

    assert rendering_context.results is proxies
    assert regression.weblog_rendering_failures(rendering_context) == [f'generator: {phase}']


def test_successful_generation_records_no_failures(rendering_context: SimpleNamespace) -> None:
    """A successful generator pass does not create a failure record."""
    htmlrenderer.WebLogGenerator.render(rendering_context)
    assert regression.weblog_rendering_failures(rendering_context) == []


def test_stage_failure_is_recorded_when_error_page_fails(
    rendering_context: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Retain the stage error even when rendering its diagnostic page also fails."""
    details = htmlrenderer.T2_4MDetailsRenderer
    path = tmp_path / 'stage1.html'
    monkeypatch.setattr(details, 'get_path', Mock(return_value=str(path)))
    monkeypatch.setattr(details, 'get_file', Mock(side_effect=lambda *args: path.open('w')))
    monkeypatch.setattr(htmlrenderer.mako.exceptions, 'text_error_template', Mock(side_effect=ValueError('error page')))
    result = SimpleNamespace(stage_number=1)
    renderer = SimpleNamespace(render=Mock(side_effect=ValueError('stage failure')))

    with pytest.raises(ValueError, match='error page'):
        details.render_result(renderer, rendering_context, result)

    assert regression.weblog_rendering_failures(rendering_context) == [1]


def test_stage_diagnostics_precede_failed_notification(
    rendering_context: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Keep logs and the diagnostic page when failure notification raises."""
    details = htmlrenderer.T2_4MDetailsRenderer
    output = StringIO()
    log = Mock()
    monkeypatch.setattr(htmlrenderer, 'LOG', log)
    monkeypatch.setattr(details, 'get_path', Mock(return_value=str(tmp_path / 'stage1.html')))
    monkeypatch.setattr(details, 'get_file', Mock(return_value=nullcontext(output)))
    monkeypatch.setattr(
        htmlrenderer.mako.exceptions,
        'text_error_template',
        Mock(return_value=SimpleNamespace(render=lambda: 'traceback')),
    )
    monkeypatch.setattr(
        htmlrenderer.mako.exceptions,
        'html_error_template',
        Mock(return_value=SimpleNamespace(render=lambda: b'<html>stage failure</html>')),
    )

    def send_message(event: eventbus.WebLogStageLifecycleEvent) -> None:
        if isinstance(event, eventbus.WebLogStageRenderingAbnormalExitEvent):
            log.warning.assert_called_once_with('Template generation failed for %s', details.__name__)
            log.debug.assert_called_once_with('traceback')
            assert output.getvalue() == '<html>stage failure</html>'
            raise RuntimeError('notification failure')

    monkeypatch.setattr(eventbus, 'send_message', send_message)
    renderer = SimpleNamespace(render=Mock(side_effect=ValueError('stage failure')))
    with pytest.raises(RuntimeError, match='notification failure'):
        details.render_result(renderer, rendering_context, SimpleNamespace(stage_number=1))


def test_renderer_logs_before_failed_notification(
    rendering_context: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Log the original rendering error before a notification can raise."""
    error = ValueError('renderer failure')
    renderer = SimpleNamespace(__name__='FailedRenderer', render=Mock(side_effect=error))
    log = Mock()
    monkeypatch.setattr(htmlrenderer, 'LOG', log)
    monkeypatch.setattr(htmlrenderer.WebLogGenerator, 'renderers', [renderer])

    def send_message(event: eventbus.WebLogRenderingAbnormalExitEvent) -> None:
        log.exception.assert_called_once_with('Error generating weblog (%s): %s', 'renderer: FailedRenderer', error)
        raise RuntimeError('notification failure')

    monkeypatch.setattr(eventbus, 'send_message', send_message)
    proxies = rendering_context.results
    with pytest.raises(RuntimeError, match='notification failure'):
        htmlrenderer.WebLogGenerator.render(rendering_context)
    assert rendering_context.results is proxies


def test_failure_records_support_task_summary(rendering_context: SimpleNamespace, tmp_path: Path) -> None:
    """The task summary can read timing data containing non-stage failure records."""
    eventbus.send_message(eventbus.WebLogRenderingAbnormalExitEvent(rendering_context.name, 'renderer: test'))
    rendering_context.project_structure = SimpleNamespace(ppr_file='')
    display_context = htmlrenderer.T1_4MRenderer.get_display_context(rendering_context)
    assert display_context['task_duration'] == []
    with shelve.open(str(tmp_path / 'test_context.timetracker'), 'r') as db:
        assert db['weblog_renderer_failures']['renderer: test'].state == 'abnormal exit'


def test_ms_summary_failure_is_retained_when_empty_page_is_skipped(
    rendering_context: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Detect the MS overview failure even when the next pass skips its empty output."""
    renderer = htmlrenderer.T2_1DetailsRenderer
    ms = SimpleNamespace(basename='test_small.ms')
    session = SimpleNamespace(name='1', mses=[ms])
    monkeypatch.setattr(htmlrenderer.Session, 'get_sessions', Mock(return_value=[session]))
    monkeypatch.setattr(renderer, 'get_display_context', Mock(side_effect=ValueError('MS summary')))
    monkeypatch.setattr(htmlrenderer.WebLogGenerator, 'renderers', [renderer])

    htmlrenderer.WebLogGenerator.render(rendering_context)
    path = tmp_path / 'session1' / 'test_small.ms' / renderer.output_file
    assert path.read_text() == ''
    htmlrenderer.WebLogGenerator.render(rendering_context)

    renderer.get_display_context.assert_called_once_with(rendering_context, ms)
    assert regression.weblog_rendering_failures(rendering_context) == ['renderer: T2_1DetailsRenderer']
