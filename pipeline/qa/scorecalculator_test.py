"""Unit tests for the qa/scorecalculator.py module.

Covers line range and channel heuristics, QA score calculations, the log_qa
decorator, and behavior when DISABLE_WEBLOG or DISABLE_QA is enabled.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import numpy as np
import pytest

import pipeline.infrastructure.pipelineqa as pqa
import pipeline.qa.scorecalculator as qacalc
from pipeline.infrastructure import basetask
from pipeline.infrastructure.renderer import rendererutils
from pipeline.qa import common_scores


@pytest.mark.parametrize(
    'lines, expected',
    [
        ([(10, 5, True)], [(8, 13)]),
        ([(10, 5, False)], []),
        # round-off tests
        ([(5.0, 10, True)], [(0, 10)]),
        ([(5.2, 10.1, True)], [(0, 10)]),
        ([(5.6, 10.1, True)], [(1, 11)]),
    ],
)
def test_get_line_ranges(lines: list[tuple[int, int, bool]], expected: list[tuple[int, int]]):
    """Test get_line_ranges helper function."""
    line_ranges = qacalc.get_line_ranges(lines)
    assert line_ranges == expected


@pytest.mark.parametrize(
    'lines, nchan, edge, expected',
    [
        # line not extend to the edge
        ([(1020, 1030)], 2048, (0, 0), False),
        ([(1, 11)], 1024, (0, 0), False),
        ([(800, 1022)], 1024, (0, 0), False),
        # narrow edge lines
        ([(0, 10)], 1024, (0, 0), True),
        ([(0, 203)], 1024, (0, 0), True),
        ([(990, 1023)], 1024, (0, 0), True),
        ([(-10, 200)], 1024, (0, 0), True),
        ([(900, 2047)], 1024, (0, 0), True),
        # wide edge lines
        ([(0, 204)], 1024, (0, 0), True),
        ([(800, 1023)], 1024, (0, 0), True),
        ([(800, 1024)], 1024, (0, 0), True),
        ([(0, 1023)], 1024, (0, 0), True),
        ([(-10, 210)], 1024, (0, 0), True),
        ([(800, 2047)], 1024, (0, 0), True),
        # edge excuded
        ([(2, 11)], 1024, (2, 0), True),
        ([(2, 11)], 1024, (1, 0), False),
        ([(800, 1021)], 1024, (0, 2), True),
        ([(800, 1021)], 1024, (0, 1), False),
    ],
)
def test_examine_sd_edge_lines(lines: list[tuple[int, int]], nchan: int, edge: tuple[int, int], expected: float):
    """Test examine_sd_edge_lines helper function."""
    score = qacalc.examine_sd_edge_lines(lines, nchan, edge)
    assert score == expected


@pytest.mark.parametrize(
    'lines, nchan, edge, expected',
    [
        # single narrow line
        ([(1020, 1030)], 2048, (0, 0), False),
        ([(500, 840)], 1024, (0, 0), False),
        ([(1000, 1681)], 2048, (0, 0), False),
        # single wide line that lowers QA score
        ([(0, 1023)], 1024, (0, 0), True),
        ([(0, 2047)], 1024, (0, 0), True),
        ([(500, 841)], 1024, (0, 0), True),
        ([(1000, 1682)], 2048, (0, 0), True),
        # multiple lines, less coverage than threshold
        ([(100, 199), (300, 399), (500, 599), (700, 740)], 1024, (0, 0), False),
        # multiple lines, enough coverage to lower QA score
        ([(100, 199), (300, 399), (500, 599), (700, 741)], 1024, (0, 0), True),
        # edge excluded
        ([(501, 840)], 1024, (3, 2), True),
        ([(501, 840)], 1024, (5, 0), True),
        ([(501, 840)], 1024, (0, 5), True),
    ],
)
def test_examine_sd_wide_lines(lines: list[tuple[int, int]], nchan: int, edge: tuple[int, int], expected: float):
    """Test examine_sd_wide_lines helper function."""
    score = qacalc.examine_sd_wide_lines(lines, nchan, edge)
    assert score == expected


@pytest.mark.parametrize(
    'edge, nchan, sideband, ranges, expected',
    [
        ((0, 0), 16, 1, [(3, 5), (9, 12)], [(3, 5), (9, 12)]),
        ((0, 0), 16, -1, [(3, 5), (9, 12)], [(3, 6), (10, 12)]),
        ((1, 0), 16, 1, [(3, 5), (9, 12)], [(2, 4), (8, 11)]),
        ((1, 1), 16, 1, [(3, 5), (9, 12)], [(2, 4), (8, 11)]),
        ((1, 0), 16, -1, [(3, 5), (9, 12)], [(3, 6), (10, 12)]),
        ((1, 1), 16, -1, [(3, 5), (9, 12)], [(2, 5), (9, 11)]),
    ],
)
def test_channel_ranges_for_image(
    edge: tuple[int, int], nchan: int, sideband: int, ranges: list[tuple[int, int]], expected: list[tuple[int, int]]
):
    """Test channel_ranges_for_image helper function."""
    ranges_image = qacalc.channel_ranges_for_image(edge, nchan, sideband, ranges)
    assert ranges_image == expected


# --- Tests for log_qa decorator, DISABLE_WEBLOG, and DISABLE_QA handling ---


@pytest.mark.parametrize(
    'return_val, expected_infos, expected_warns',
    [
        # Single score: optimal vs suboptimal
        (pqa.QAScore(1.0, longmsg='Opt', shortmsg='Opt'), ['Opt'], []),
        (pqa.QAScore(0.5, longmsg='Sub', shortmsg='Sub'), [], ['Sub']),
        # List of scores: verify each score is logged rather than only the first
        ([pqa.QAScore(1.0, longmsg='S1'), pqa.QAScore(0.3, longmsg='S2')], ['S1'], ['S2']),
        # Tuple with non-QAScore items
        ((pqa.QAScore(0.95, longmsg='TupleOpt'), 123, 'extra'), ['TupleOpt'], []),
        # Empty collections, None, and non-score returns
        ([], [], []),
        ((), [], []),
        (None, [], []),
        (0.85, [], []),
    ],
)
def test_log_qa_weblog_disabled(return_val, expected_infos, expected_warns, monkeypatch):
    monkeypatch.setattr(basetask, 'DISABLE_WEBLOG', True)

    @qacalc.log_qa
    def dummy(self):
        return return_val

    with patch.object(common_scores.LOG, 'info') as mock_info, patch.object(common_scores.LOG, 'warning') as mock_warn:
        assert dummy(None) == return_val
        assert [c.args[0] for c in mock_info.call_args_list] == expected_infos
        assert [c.args[0] for c in mock_warn.call_args_list] == expected_warns


def test_log_qa_weblog_enabled(monkeypatch):
    monkeypatch.setattr(basetask, 'DISABLE_WEBLOG', False)
    score = pqa.QAScore(0.5, longmsg='Sub', shortmsg='Sub')

    @qacalc.log_qa
    def dummy(self):
        return score

    with patch.object(common_scores.LOG, 'info') as mock_info, patch.object(common_scores.LOG, 'warning') as mock_warn:
        assert dummy(None) is score
        mock_info.assert_not_called()
        mock_warn.assert_not_called()


def test_score_amp_vs_time_plots_weblog_disabled(monkeypatch):
    monkeypatch.setattr(basetask, 'DISABLE_WEBLOG', True)
    assert qacalc.score_amp_vs_time_plots(None, None) == []


class DummyResults(basetask.Results):
    def __init__(self):
        super().__init__()
        self.stage_number = 1
        self.timestamps = None
        self.inputs = {}

    def merge_with_context(self, context):
        pass


@pytest.mark.parametrize('disable_qa, should_call', [(True, False), (False, True)])
def test_results_accept_respects_disable_qa(disable_qa, should_call, monkeypatch):
    monkeypatch.setattr(basetask, 'DISABLE_WEBLOG', True)
    monkeypatch.setattr(basetask, 'DISABLE_QA', disable_qa)

    context = MagicMock()
    context.results = []
    results = DummyResults()

    with (
        patch.object(pqa.qa_registry, 'do_qa') as mock_do_qa,
        patch.object(basetask.LOG, 'isEnabledFor', return_value=False),
        patch.object(
            basetask.ResultsProxy, 'write', autospec=True, side_effect=lambda self, r: setattr(self, 'uuid', r.uuid)
        ),
        patch('pipeline.infrastructure.basetask.write_pipeline_casa_tasks'),
        patch('pipeline.infrastructure.eventbus.send_message'),
    ):
        results.accept(context)
        if should_call:
            mock_do_qa.assert_called_once_with(context, results)
        else:
            mock_do_qa.assert_not_called()


@pytest.mark.parametrize(
    'delays, expected_score, expected_message',
    [
        ([0.0], 1.0, 'Median delay <= 15 ns'),
        ([15.0, -15.0], 1.0, 'Median delay <= 15 ns'),
        ([16.0, -16.0], 0.33, 'Median delay > 15 ns'),
        ([], 0.33, 'Empty delay data'),
    ],
)
def test_score_testBPdcals_delay(delays, expected_score, expected_message):
    """Preserve main's nanosecond threshold and handling of empty delay tables."""
    from pipeline.qa import hifv_scores

    with patch.object(hifv_scores.casa_tools, 'TableReader') as reader:
        reader.return_value.__enter__.return_value.getcol.return_value = np.array(delays)
        score = qacalc.score_testBPdcals_delay('test_small.ms', 'test_delay.cal', 'L')

    assert score.score == expected_score
    assert score.longmsg == f'{expected_message} for L band'


def test_submodule_exports():
    """Verify that all submodule symbols are present both in the submodule and the facade."""
    from pipeline.qa import common_scores, hif_scores, hifa_scores, hifv_scores, hsd_scores

    submodules = [common_scores, hif_scores, hifa_scores, hifv_scores, hsd_scores]
    exported_names = []
    for mod in submodules:
        assert hasattr(mod, '__all__')
        assert len(mod.__all__) > 0
        exported_names.extend(mod.__all__)
        for sym in mod.__all__:
            assert hasattr(mod, sym), f'{mod.__name__} missing symbol {sym}'
            assert getattr(qacalc, sym) is getattr(mod, sym), (
                f'{sym} on qacalc is not identical to {mod.__name__}.{sym}'
            )
    assert len(exported_names) == len(set(exported_names)), 'Duplicate submodule exports'
    assert sorted(exported_names) == qacalc.__all__


def test_linear_score_calculation():
    """Verify linear_score behavior from common_scores and qacalc."""
    from pipeline.qa.common_scores import linear_score

    assert linear_score(0.0, 0.0, 1.0, 0.0, 1.0) == 0.0
    assert linear_score(0.5, 0.0, 1.0, 0.0, 1.0) == 0.5
    assert linear_score(1.0, 0.0, 1.0, 0.0, 1.0) == 1.0
    assert qacalc.linear_score(0.5, 0.0, 1.0, 0.0, 1.0) == 0.5


@pytest.mark.parametrize(
    'flagged, expected',
    [
        (10, rendererutils.SCORE_THRESHOLD_OPTIMAL),
        (85, rendererutils.SCORE_THRESHOLD_OPTIMAL),
        (86, rendererutils.SCORE_THRESHOLD_ERROR),
    ]
)
def test_applycal_score_total_flagged(flagged, expected):
    """Test applycal_score_total_flagged against the 85% total flagged limit."""
    score = qacalc.applycal_score_total_flagged(MagicMock(), {'flagged': flagged, 'total': 100})
    assert score.score == expected


@pytest.mark.parametrize(
    'cgc_counts, target_counts, expected',
    [
        ((0, 10, 100), (0, 10, 100), [rendererutils.SCORE_THRESHOLD_OPTIMAL]),
        ((0, 10, 100), (0, 30, 100), [rendererutils.SCORE_THRESHOLD_OPTIMAL]),
        ((0, 10, 100), (0, 31, 100), [rendererutils.SCORE_THRESHOLD_ERROR]),
        ((0, 31, 100), (0, 10, 100), [rendererutils.SCORE_THRESHOLD_ERROR]),
        # one score for the CGC and one for the target
        ((0, 31, 100), (0, 31, 100), [rendererutils.SCORE_THRESHOLD_ERROR, rendererutils.SCORE_THRESHOLD_ERROR]),
        # data flagged before applycal does not count
        ((0, 10, 100), (50, 60, 100), [rendererutils.SCORE_THRESHOLD_OPTIMAL]),
    ]
)
def test_applycal_score_additional_flagged(cgc_counts, target_counts, expected):
    """Test applycal_score_additional_flagged against the 30% per-field additional flagging limit."""
    band_stats = {'L': {'CGC': {'spw': {0: cgc_counts}}, 'T1': {'spw': {0: target_counts}}}}
    scores = qacalc.applycal_score_additional_flagged(MagicMock(), band_stats, ['CGC'], ['T1'])
    assert [s.score for s in scores] == expected


@pytest.mark.parametrize(
    'cgc_fields, target_fields, band_stats',
    [
        ([], [], {'L': {'CGC': {'spw': {0: (0, 10, 100)}}, 'T1': {'spw': {0: (0, 10, 100)}}}}),
        (['CGC'], ['T1'], {}),
        (['CGC'], ['T1'], {'L': {}}),
        (['CGC'], ['T1'], {'L': {'CGC': {'spw': {0: (0, 0, 0)}}, 'T1': {'spw': {0: (0, 0, 0)}}}}),
    ]
)
def test_applycal_score_additional_flagged_no_data(cgc_fields, target_fields, band_stats):
    """Test applycal_score_additional_flagged returns no score when no field has data."""
    scores = qacalc.applycal_score_additional_flagged(MagicMock(), band_stats, cgc_fields, target_fields)
    assert scores == []


@pytest.mark.parametrize(
    'cgc_counts, target_counts, expected',
    [
        ((0, 10, 100), (0, 10, 100), [rendererutils.SCORE_THRESHOLD_OPTIMAL]),
        ((0, 10, 100), (0, 11, 100), [rendererutils.SCORE_THRESHOLD_OPTIMAL]),
        ((0, 10, 100), (0, 12, 100), [rendererutils.SCORE_THRESHOLD_ERROR]),
        ((0, 0, 100), (0, 0, 100), [rendererutils.SCORE_THRESHOLD_OPTIMAL]),
        # target change above 1.1x the CGC change but below the 1% floor
        ((0, 0, 10000), (0, 11, 10000), [rendererutils.SCORE_THRESHOLD_OPTIMAL]),
        # no CGC data in the band
        ((0, 0, 0), (0, 10, 100), []),
    ]
)
def test_applycal_score_target_vs_cgc_additional(cgc_counts, target_counts, expected):
    """Test applycal_score_target_vs_cgc_additional against the 1.1x target vs. CGC limit and 1% floor."""
    band_stats = {'L': {'CGC': {'spw': {0: cgc_counts}}, 'T1': {'spw': {0: target_counts}}}}
    scores = qacalc.applycal_score_target_vs_cgc_additional(MagicMock(), band_stats, ['CGC'], ['T1'])
    assert [s.score for s in scores] == expected


def test_applycal_score_target_vs_cgc_additional_per_target():
    """Each science target is compared to the CGCs individually, not summed with the other targets."""
    band_stats = {
        'L': {
            'CGC': {'spw': {0: (0, 10, 100)}},
            'T1': {'spw': {0: (0, 20, 100)}},
            'T2': {'spw': {0: (0, 0, 100)}},
        }
    }
    scores = qacalc.applycal_score_target_vs_cgc_additional(MagicMock(), band_stats, ['CGC'], ['T1', 'T2'])
    assert [s.score for s in scores] == [rendererutils.SCORE_THRESHOLD_ERROR]
    assert 'T1' in scores[0].longmsg
    assert 'T2' not in scores[0].longmsg


@pytest.mark.parametrize(
    'specline_window, target_counts, expected',
    [
        (True, (0, 10, 100), [rendererutils.SCORE_THRESHOLD_OPTIMAL]),
        (True, (0, 100, 100), [rendererutils.SCORE_THRESHOLD_ERROR]),
        # already fully flagged before applycal
        (True, (100, 100, 100), [rendererutils.SCORE_THRESHOLD_OPTIMAL]),
        # continuum windows are not scored
        (False, (0, 100, 100), []),
    ]
)
def test_applycal_score_specline_spws_flagged(specline_window, target_counts, expected):
    """Test applycal_score_specline_spws_flagged for spectral line windows fully flagged on targets."""
    ms = MagicMock()
    ms.get_spectral_windows.return_value = [MagicMock(id=0, specline_window=specline_window)]
    ms.get_vla_spw2band.return_value = {0: 'L'}
    band_stats = {'L': {'T1': {'spw': {0: target_counts}}}}
    scores = qacalc.applycal_score_specline_spws_flagged(ms, band_stats, ['T1'])
    assert [s.score for s in scores] == expected


@pytest.mark.parametrize(
    'target_fields, band_stats',
    [
        ([], {'L': {'T1': {'spw': {0: (0, 100, 100)}}}}),
        (['T1'], {'L': {'T1': {'spw': {0: (0, 0, 0)}}}}),
        # target not observed in the spectral line window
        (['T1'], {'L': {'T1': {'spw': {1: (0, 100, 100)}}}}),
        # spectral line window in a band with no stats
        (['T1'], {'C': {'T1': {'spw': {0: (0, 100, 100)}}}}),
    ]
)
def test_applycal_score_specline_spws_flagged_no_data(target_fields, band_stats):
    """Test applycal_score_specline_spws_flagged returns no score when no target has spectral line data."""
    ms = MagicMock()
    ms.get_spectral_windows.return_value = [MagicMock(id=0, specline_window=True)]
    ms.get_vla_spw2band.return_value = {0: 'L'}
    scores = qacalc.applycal_score_specline_spws_flagged(ms, band_stats, target_fields)
    assert scores == []
