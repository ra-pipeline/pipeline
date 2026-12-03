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


def _mock_vla_ms_two_basebands():
    """Mock VLA MS with K band basebands A1C1 (spws 0, 1) and B1D1 (spws 2, 3)."""
    ms = MagicMock()
    ms.basename = 'test.ms'
    ms.get_vla_baseband_spws.return_value = {
        'K': {'A1C1': [{0: None}, {1: None}], 'B1D1': [{2: None}, {3: None}]},
    }
    ms.get_data_description.return_value.get_polarization_label.side_effect = {0: 'RR', 1: 'LL'}.__getitem__
    return ms


def _mock_delay_table(reader, delays, flags=None):
    """Patch TableReader to serve a K table; delays is (npol, nrow) in ns, rows ordered by spw 0..3 per antenna."""
    delays = np.asarray(delays, dtype=float)
    flags = np.zeros(delays.shape, dtype=bool) if flags is None else np.asarray(flags)
    nrow = delays.shape[1]
    columns = {
        'FPARAM': delays[:, np.newaxis, :],
        'FLAG': flags[:, np.newaxis, :],
        'SPECTRAL_WINDOW_ID': np.tile(np.arange(4), nrow // 4),
    }
    reader.return_value.__enter__.return_value.getcol.side_effect = lambda name: columns[name]


@pytest.mark.parametrize(
    'r_delays_a1c1, l_delays_a1c1, expected_scores, bad_pol, expected_metric',
    [
        # all basebands well below the limit
        ([5.0, -5.0], [3.0, 3.0], [1.0, 1.0], None, 5.0),
        # exactly at the limit is still acceptable
        ([100.0, -100.0], [3.0, 3.0], [1.0, 1.0], None, 100.0),
        # RR polarization in A1C1 above the limit (sign of the delay is ignored)
        ([150.0, -150.0], [3.0, 3.0], [0.33, 1.0], 'RR', 150.0),
        # both polarizations in A1C1 above the limit
        ([150.0, 150.0], [-120.0, 130.0], [0.33, 1.0], 'RR, LL', 150.0),
    ],
)
def test_score_finalcals_median_delay(r_delays_a1c1, l_delays_a1c1, expected_scores, bad_pol, expected_metric):
    """PIPE-2585: median delay > 100 ns for a whole polarization gives a low score for that baseband only."""
    from pipeline.qa import hifv_scores

    # 4 antennas x 4 spws; spws 0-1 (A1C1) use the given values per antenna pair, spws 2-3 (B1D1) are 2 ns.
    r_row, l_row = [], []
    for ant in range(4):
        r_row += [r_delays_a1c1[ant % 2]] * 2 + [2.0, 2.0]
        l_row += [l_delays_a1c1[ant % 2]] * 2 + [2.0, 2.0]

    with patch.object(hifv_scores.casa_tools, 'TableReader') as reader:
        _mock_delay_table(reader, [r_row, l_row])
        scores = qacalc.score_finalcals_median_delay(_mock_vla_ms_two_basebands(), 'finaldelay.tbl')

    assert [s.score for s in scores] == expected_scores
    assert [s.applies_to.spw for s in scores] == [{0, 1}, {2, 3}]
    assert 'K band baseband A1C1' in scores[0].longmsg
    # The exported metric is the largest polarization median delay in ns, not the QA score.
    assert scores[0].origin.metric_units == 'ns'
    assert scores[0].origin.metric_score == expected_metric
    assert scores[1].origin.metric_score == 2.0
    if bad_pol:
        assert scores[0].longmsg.startswith(f'Median delay > 100 ns for polarization {bad_pol} ')
    else:
        assert scores[0].longmsg.startswith('Median delay <= 100 ns')


def test_score_finalcals_median_delay_ignores_flagged_solutions():
    """Flagged solutions are excluded; a fully flagged baseband gets a low score."""
    from pipeline.qa import hifv_scores

    # RR: A1C1 has two 500 ns solutions that are flagged and two 10 ns ones that are not. B1D1 is fully flagged.
    delays = [[500.0, 500.0, 1.0, 1.0, 10.0, 10.0, 1.0, 1.0],
              [10.0, 10.0, 1.0, 1.0, 10.0, 10.0, 1.0, 1.0]]
    flags = [[True, True, True, True, False, False, True, True],
             [False, False, True, True, False, False, True, True]]

    with patch.object(hifv_scores.casa_tools, 'TableReader') as reader:
        _mock_delay_table(reader, delays, flags)
        scores = qacalc.score_finalcals_median_delay(_mock_vla_ms_two_basebands(), 'finaldelay.tbl')

    assert [s.score for s in scores] == [1.0, 0.33]
    assert 'RR: 10.00 ns, LL: 10.00 ns' in scores[0].longmsg
    assert scores[1].longmsg == 'All delay solutions are flagged in K band baseband B1D1'
    assert scores[1].applies_to.spw == {2, 3}
    assert scores[1].origin.metric_score == 'N/A'


def test_score_finalcals_median_delay_one_polarization_flagged():
    """A whole polarization flagged in a baseband gives a low score even if the other one is fine."""
    from pipeline.qa import hifv_scores

    delays = [[2.0] * 8, [2.0] * 8]
    flags = [[False] * 8, [True, True, False, False] * 2]  # LL fully flagged in A1C1 (spws 0, 1)

    with patch.object(hifv_scores.casa_tools, 'TableReader') as reader:
        _mock_delay_table(reader, delays, flags)
        scores = qacalc.score_finalcals_median_delay(_mock_vla_ms_two_basebands(), 'finaldelay.tbl')

    assert [s.score for s in scores] == [0.33, 1.0]
    assert scores[0].longmsg == (
        'all delay solutions flagged for polarization LL in K band baseband A1C1 (RR: 2.00 ns, LL: all flagged)'
    )
    assert scores[0].shortmsg == 'Delays flagged in K band baseband A1C1'
    assert scores[0].origin.metric_score == 2.0


def test_score_finalcals_median_delay_without_data_description():
    """If the spw has no data description, polarization numbers are used as labels instead of failing."""
    from pipeline.qa import hifv_scores

    ms = _mock_vla_ms_two_basebands()
    ms.get_data_description.return_value = None
    with patch.object(hifv_scores.casa_tools, 'TableReader') as reader:
        _mock_delay_table(reader, [[150.0, 150.0, 2.0, 2.0] * 2, [2.0] * 8])  # RR in A1C1 (spws 0, 1) at 150 ns
        scores = qacalc.score_finalcals_median_delay(ms, 'finaldelay.tbl')

    assert [s.score for s in scores] == [0.33, 1.0]
    assert scores[0].longmsg.startswith('Median delay > 100 ns for polarization 0 ')
    assert '(0: 150.00 ns, 1: 2.00 ns)' in scores[0].longmsg
