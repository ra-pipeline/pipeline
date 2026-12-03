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


def _mock_vla_ms_two_bands(nant=4):
    """Mock VLA MS with K band (spws 0, 1) and Ku band (spws 2, 3) and antennas ea01..eaNN."""
    ms = MagicMock()
    ms.basename = 'test.ms'
    ms.get_vla_spw2band.return_value = {0: 'K', 1: 'K', 2: 'U', 3: 'U'}
    antennas = []
    for ant in range(nant):
        antenna = MagicMock()
        antenna.id = ant
        antenna.name = f'ea{ant + 1:02d}'
        antennas.append(antenna)
    ms.antennas = antennas
    science_spws = []
    for spw_id in range(5):
        spw = MagicMock()
        spw.id = spw_id
        science_spws.append(spw)
    ms.get_spectral_windows.return_value = science_spws
    return ms


def _flagged_soln(unflagged, total=10):
    """Build a getCalFlaggedSoln()-like dict; unflagged[ant][spw] is the number of unflagged solutions per pol."""
    return {
        'antspw': {
            ant: {
                spw: {pol: {'total': total, 'flagged': float(total - n)} for pol in (0, 1)}
                for spw, n in enumerate(per_spw)
            }
            for ant, per_spw in enumerate(unflagged)
        }
    }


@pytest.mark.parametrize(
    'k_unflagged, expected_k_score, expected_bad',
    [
        # all antennas have 100 s left
        ([10, 10, 10, 10], 1.0, 0),
        # exactly half of the antennas is not a majority
        ([1, 1, 10, 10], 1.0, 2),
        # 3 of 4 antennas with 10 s left
        ([1, 1, 1, 10], 0.33, 3),
        # exactly 30 s counts as too little (<= 30 s)
        ([3, 3, 3, 4], 0.33, 3),
    ],
)
def test_score_finalcals_bpcal_unflagged_time(k_unflagged, expected_k_score, expected_bad):
    """PIPE-2585: <= 30 s of unflagged BP calibrator data on most antennas gives a low score for that band only."""
    # spws 0, 1 (K band) use the given counts per antenna; spws 2, 3 (Ku band) keep all 10 solutions.
    flagged_soln = _flagged_soln([[n, n, 10, 10] for n in k_unflagged])

    scores = qacalc.score_finalcals_bpcal_unflagged_time(_mock_vla_ms_two_bands(), flagged_soln, {'K': 10.0, 'U': 10.0})

    assert [s.score for s in scores] == [expected_k_score, 1.0]
    assert [s.applies_to.spw for s in scores] == [{0, 1}, {2, 3}]
    assert scores[0].origin.metric_score == expected_bad
    assert scores[0].origin.metric_units == 'antennas'
    assert scores[0].longmsg.startswith(
        f'{expected_bad} of 4 antennas in K band have <= 30 s of unflagged BP calibrator data '
        '(median over spws) in at least one polarization'
    )
    assert scores[1].longmsg == (
        '0 of 4 antennas in KU band have <= 30 s of unflagged BP calibrator data '
        '(median over spws) in at least one polarization'
    )
    if expected_k_score < 1.0:
        assert scores[0].shortmsg == 'Little unflagged BP calibrator data in K band'
        assert scores[0].longmsg.endswith('(ea01, ea02, ea03)')


def test_score_finalcals_bpcal_unflagged_time_uses_median_over_spws():
    """One fully flagged spw does not make an antenna bad if the median over its spws is above 30 s."""
    # K band has spws 0, 1; add spw 4 to K so each antenna has three K spws: two good, one fully flagged.
    ms = _mock_vla_ms_two_bands()
    ms.get_vla_spw2band.return_value = {0: 'K', 1: 'K', 2: 'U', 3: 'U', 4: 'K'}
    flagged_soln = _flagged_soln([[10, 10, 10, 10, 0]] * 4)

    scores = qacalc.score_finalcals_bpcal_unflagged_time(ms, flagged_soln, {'K': 10.0, 'U': 10.0})

    assert [s.score for s in scores] == [1.0, 1.0]
    assert scores[0].origin.metric_score == 0


def test_score_finalcals_bpcal_unflagged_time_any_polarization_makes_antenna_bad():
    """One fully flagged polarization makes an antenna bad, even if the other polarization is fine."""
    flagged_soln = _flagged_soln([[10, 10, 10, 10]] * 4)
    for ant in (0, 1, 2):
        for spw in (0, 1):
            flagged_soln['antspw'][ant][spw][1]['flagged'] = 10.0  # second polarization fully flagged in K band

    scores = qacalc.score_finalcals_bpcal_unflagged_time(_mock_vla_ms_two_bands(), flagged_soln, {'K': 10.0, 'U': 10.0})

    assert [s.score for s in scores] == [0.33, 1.0]
    assert scores[0].origin.metric_score == 3
    assert scores[0].longmsg.endswith('(ea01, ea02, ea03)')


def test_score_finalcals_bpcal_unflagged_time_skips_band_without_solint():
    """A band without a valid solution interval is skipped with a warning; the other bands are still scored."""
    from pipeline.qa import hifv_scores

    flagged_soln = _flagged_soln([[10, 10, 10, 10]] * 4)
    with patch.object(hifv_scores.LOG, 'warning') as mock_warning:
        scores = qacalc.score_finalcals_bpcal_unflagged_time(
            _mock_vla_ms_two_bands(), flagged_soln, {'K': 0.0, 'U': 10.0}
        )

    assert [s.applies_to.spw for s in scores] == [{2, 3}]
    mock_warning.assert_called_once()
    assert mock_warning.call_args.args[2] == 'K'


def test_score_finalcals_bpcal_unflagged_time_science_spws_only():
    """Non-science spws of a band are not listed in applies_to."""
    ms = _mock_vla_ms_two_bands()
    ms.get_vla_spw2band.return_value = {0: 'K', 1: 'K', 2: 'U', 3: 'U', 9: 'K'}  # spw 9: non-science K-band spw
    flagged_soln = _flagged_soln([[10, 10, 10, 10]] * 4)

    scores = qacalc.score_finalcals_bpcal_unflagged_time(ms, flagged_soln, {'K': 10.0, 'U': 10.0})

    assert [s.applies_to.spw for s in scores] == [{0, 1}, {2, 3}]


def _mock_bp_table(reader, rms_deg, nant=6, nchan=20, edge_phase_deg=None, flagged=(), nfield=1):
    """Patch TableReader to serve a B table with K band spws 0-3 for nant antennas.

    rms_deg(ant, spw, pol) gives the phase RMS: channel phases alternate between +rms and -rms. With
    nfield > 1 the table holds one row per field for each antenna/spw (as when several bandpass
    calibrator fields are solved), and rms_deg is called as rms_deg(ant, spw, pol, field).
    edge_phase_deg, if given, puts that phase in the first channel (outside the inner 80%).
    flagged lists (ant, spw, pol) entries whose channels are all flagged.
    """
    antennas, spws, cparam, flags = [], [], {}, {}
    row = 0
    for field in range(nfield):
        for ant in range(nant):
            for spw in range(4):
                row += 1
                data = np.ones((2, nchan, 1), dtype=complex)
                flag = np.zeros((2, nchan, 1), dtype=bool)
                for pol in range(2):
                    rms = rms_deg(ant, spw, pol) if nfield == 1 else rms_deg(ant, spw, pol, field)
                    signs = np.where(np.arange(nchan) % 2 == 0, 1.0, -1.0)
                    data[pol, :, 0] = np.exp(1j * np.radians(signs * rms))
                    if edge_phase_deg is not None:
                        data[pol, 0, 0] = np.exp(1j * np.radians(edge_phase_deg))
                    if (ant, spw, pol) in flagged:
                        flag[pol] = True
                antennas.append(ant)
                spws.append(spw)
                cparam[f'r{row}'] = data
                flags[f'r{row}'] = flag
    tb = reader.return_value.__enter__.return_value
    tb.getcol.side_effect = {'ANTENNA1': np.array(antennas), 'SPECTRAL_WINDOW_ID': np.array(spws)}.__getitem__
    tb.getvarcol.side_effect = {'CPARAM': cparam, 'FLAG': flags}.__getitem__


def _mock_vla_ms_bp(nant=6):
    ms = _mock_vla_ms_two_basebands()
    antennas = []
    for ant in range(nant):
        antenna = MagicMock()
        antenna.id = ant
        antenna.name = f'ea{ant + 1:02d}'
        antennas.append(antenna)
    ms.antennas = antennas
    return ms


# Typical antennas: 2.0-2.5 deg phase RMS. With a sixth antenna at 4.0 deg: median 2.25, MAD 0.2,
# scaled MAD 0.3, threshold 2.25 + 4 x 0.3 = 3.45 deg, so 4.0 deg is an outlier.
_TYPICAL_RMS = [2.0, 2.1, 2.2, 2.3, 2.5]


@pytest.mark.parametrize(
    'last_rms, min_excess_deg, expected_scores',
    [
        # sixth antenna in line with the others
        (2.2, 0.0, [1.0, 1.0, 1.0, 1.0]),
        # a small excess is an outlier with the literal rule ...
        (4.0, 0.0, [0.33, 1.0, 1.0, 1.0]),
        # ... but not once a 5 deg minimum excess over the median is required
        (4.0, 5.0, [1.0, 1.0, 1.0, 1.0]),
    ],
)
def test_score_finalcals_bp_phase_rms_outliers(last_rms, min_excess_deg, expected_scores):
    """PIPE-2585: an antenna with phase RMS > median + 4 x 1.5 x MAD gives a low score for that baseband/pol."""
    from pipeline.qa import hifv_scores

    def rms(ant, spw, pol):
        if ant == 5 and spw in (0, 1) and pol == 0:
            return last_rms
        return _TYPICAL_RMS[ant % 5]

    with patch.object(hifv_scores.casa_tools, 'TableReader') as reader:
        _mock_bp_table(reader, rms)
        scores = qacalc.score_finalcals_bp_phase_rms_outliers(
            _mock_vla_ms_bp(), 'finalBPcal.tbl', min_excess_deg=min_excess_deg
        )

    # one score per baseband per polarization: A1C1 RR, A1C1 LL, B1D1 RR, B1D1 LL
    assert [s.score for s in scores] == expected_scores
    assert [s.applies_to.spw for s in scores] == [{0, 1}, {0, 1}, {2, 3}, {2, 3}]
    assert 'polarization RR in K band baseband A1C1' in scores[0].longmsg
    assert 'polarization LL in K band baseband A1C1' in scores[1].longmsg
    assert scores[0].origin.metric_units == 'antennas'
    if expected_scores[0] < 1.0:
        assert scores[0].longmsg.startswith(
            f'Bandpass phase RMS outliers for polarization RR in K band baseband A1C1: ea06 ({last_rms:.2f} deg)'
        )
        assert scores[0].shortmsg == 'Bandpass phase RMS outliers in K band baseband A1C1'
        assert scores[0].origin.metric_score == 1
    else:
        assert scores[0].longmsg.startswith('No bandpass phase RMS outliers for polarization RR')
        assert scores[0].origin.metric_score == 0


def test_score_finalcals_bp_phase_rms_outliers_ignores_edges_flags_and_refant():
    """Edge channels, flagged solutions and the reference antenna (RMS 0) do not create or hide outliers."""
    from pipeline.qa import hifv_scores

    def rms(ant, spw, pol):
        if ant == 0:
            return 0.0  # reference antenna
        if ant == 5:
            return 30.0  # would be an outlier, but all its solutions are flagged
        return _TYPICAL_RMS[ant % 5]

    flagged = {(5, spw, pol) for spw in range(4) for pol in range(2)}
    with patch.object(hifv_scores.casa_tools, 'TableReader') as reader:
        _mock_bp_table(reader, rms, edge_phase_deg=90.0, flagged=flagged)
        scores = qacalc.score_finalcals_bp_phase_rms_outliers(_mock_vla_ms_bp(), 'finalBPcal.tbl')

    assert [s.score for s in scores] == [1.0, 1.0, 1.0, 1.0]
    # antennas 1-4 only: the reference antenna and the fully flagged antenna are left out
    assert 'over 4 antennas' in scores[0].longmsg


def test_bandpass_phase_rms_handles_phase_wrap():
    """Phases scattered around +/-180 deg give the scatter, not ~180 deg."""
    from pipeline.qa import hifv_scores

    with patch.object(hifv_scores.casa_tools, 'TableReader') as reader:
        _mock_bp_table(reader, lambda ant, spw, pol: 3.0, nant=1)
        tb = reader.return_value.__enter__.return_value
        cparam = tb.getvarcol.side_effect('CPARAM')
        for data in cparam.values():
            data *= -1  # rotate every solution by 180 deg: phases now alternate 177 / -177 deg
        result = hifv_scores._bandpass_phase_rms('finalBPcal.tbl')

    assert all(len(values) == 1 and abs(values[0] - 3.0) < 1e-6 for values in result.values())


def test_score_finalcals_bp_phase_rms_outliers_pools_bandpass_fields():
    """With several bandpass fields, every field's solution is kept and pooled into the antenna's median."""
    from pipeline.qa import hifv_scores

    def rms(ant, spw, pol, field):
        if ant == 5 and pol == 0 and field == 0:
            return 20.0  # bad on the first field only; the second (last) field is fine
        return _TYPICAL_RMS[ant % 5]

    with patch.object(hifv_scores.casa_tools, 'TableReader') as reader:
        _mock_bp_table(reader, rms, nfield=2)
        per_key = hifv_scores._bandpass_phase_rms('finalBPcal.tbl')
        scores = qacalc.score_finalcals_bp_phase_rms_outliers(_mock_vla_ms_bp(), 'finalBPcal.tbl')

    # both fields are kept for each antenna/spw/pol, instead of the last row replacing the first
    assert sorted(per_key[(5, 0, 0)]) == [2.0, 20.0]
    # ea06 RR: median of [20, 2, 20, 2] over spws and fields is 11 deg, an outlier in both basebands
    assert [s.score for s in scores] == [0.33, 1.0, 0.33, 1.0]
    assert 'ea06 (11.00 deg)' in scores[0].longmsg


def _gain_table(rows):
    """Columns of a G table from rows of (ant, spw, field, scan, time, [phase per pol], [flag per pol])."""
    ant, spw, field, scan, time, phase, flag = zip(*rows)
    phase = np.radians(np.array(phase, dtype=float).T)  # (npol, nrow)
    return {
        'ANTENNA1': np.array(ant),
        'SPECTRAL_WINDOW_ID': np.array(spw),
        'FIELD_ID': np.array(field),
        'SCAN_NUMBER': np.array(scan),
        'TIME': np.array(time, dtype=float),
        'CPARAM': np.exp(1j * phase)[:, np.newaxis, :],
        'FLAG': np.array(flag, dtype=bool).T[:, np.newaxis, :],
    }


def _mock_gain_tables(reader, tables):
    """Patch TableReader to serve the given {table name: columns} G tables."""

    def open_table(name):
        context = MagicMock()
        context.__enter__.return_value.getcol.side_effect = tables[name].__getitem__
        return context

    reader.side_effect = open_table


def _short_long_tables(scatter_deg, long_phase_deg=30.0, nant=4, nshort=10):
    """Short and long solint tables for spws 0-3 (K: 0, 1; Ku: 2, 3), one field and scan.

    The long table has one solution per antenna/spw; the short phases alternate between
    long_phase +/- scatter_deg(ant, spw), so the short - long phase variance is scatter_deg**2.
    """
    short, long_ = [], []
    for ant in range(nant):
        for spw in range(4):
            long_.append((ant, spw, 0, 1, 5.0, [long_phase_deg] * 2, [False] * 2))
            for i in range(nshort):
                offset = scatter_deg(ant, spw) * (1 if i % 2 == 0 else -1)
                short.append((ant, spw, 0, 1, float(i), [long_phase_deg + offset] * 2, [False] * 2))
    return {'short.tbl': _gain_table(short), 'long.tbl': _gain_table(long_)}


@pytest.mark.parametrize(
    'n_bad, expected_k_score',
    [
        # exactly 2 antennas above the limit is not "> 2 antennas"
        (2, 1.0),
        (3, 0.55),
    ],
)
def test_score_finalcals_phase_decoherence(n_bad, expected_k_score):
    """PIPE-2585: short - long solint phase variance > 60 deg^2 on > 2 antennas gives 0.55 for that band only."""
    from pipeline.qa import hifv_scores

    # K band (spws 0, 1): n_bad antennas scatter by 10 deg (variance 100 deg^2), the rest by 5 deg (25 deg^2).
    def scatter(ant, spw):
        return 10.0 if spw in (0, 1) and ant < n_bad else 5.0

    with patch.object(hifv_scores.casa_tools, 'TableReader') as reader:
        _mock_gain_tables(reader, _short_long_tables(scatter))
        scores = qacalc.score_finalcals_phase_decoherence(_mock_vla_ms_two_bands(), 'short.tbl', 'long.tbl')

    assert [s.score for s in scores] == [expected_k_score, 1.0]
    assert [s.applies_to.spw for s in scores] == [{0, 1}, {2, 3}]
    assert scores[0].origin.metric_score == n_bad
    assert scores[0].origin.metric_units == 'antennas'
    assert scores[0].longmsg.startswith(
        f'{n_bad} of 4 antennas in K band have a short - long solint phase variance > 60 deg^2'
    )
    assert scores[1].longmsg == '0 of 4 antennas in KU band have a short - long solint phase variance > 60 deg^2'
    if expected_k_score < 1.0:
        assert scores[0].shortmsg == 'Significant phase decoherence in K band'
        assert scores[0].longmsg.endswith('(ea01 (100.0 deg^2), ea02 (100.0 deg^2), ea03 (100.0 deg^2))')


def test_short_minus_long_phase_matches_nearest_long_solution():
    """Short solutions use the nearest long solution of the same field within the max gap, across scans."""
    from pipeline.qa import hifv_scores

    # (scan, time, phase): scans 1 and 2 are contiguous; their second long solution (at 9.5 s) is
    # labelled scan 1 but covers scan 2, as CASA does with combine='scan'.
    short = [(0, 0, 0, scan, t, [phase] * 2, [False] * 2)
             for scan, t, phase in ((1, 1.0, 2.0), (1, 2.0, -2.0), (2, 9.0, 92.0), (2, 10.0, 88.0),
                                    (3, 1000.5, 182.0),  # wrapped to 2 deg
                                    (4, 500.0, 45.0))]   # no long solution within 54 s: skipped
    short += [(0, 0, 0, 1, 5.0, [0.0, 0.0], [True, True])]  # flagged: ignored
    long_ = [
        (0, 0, 0, 1, 1.5, [0.0] * 2, [False] * 2),
        (0, 0, 0, 1, 9.5, [90.0] * 2, [False] * 2),
        (0, 0, 0, 3, 1000.0, [180.0] * 2, [False] * 2),
    ]
    with patch.object(hifv_scores.casa_tools, 'TableReader') as reader:
        _mock_gain_tables(reader, {'short.tbl': _gain_table(short), 'long.tbl': _gain_table(long_)})
        diffs = hifv_scores._short_minus_long_phase('short.tbl', 'long.tbl', max_gap_s={0: 54.0})

    np.testing.assert_allclose(np.sort(diffs[(0, 0)]), [-2.0, -2.0, -2.0, -2.0, 2.0, 2.0, 2.0, 2.0, 2.0, 2.0])


@pytest.mark.parametrize('min_antennas, expected_scores', [(1, [0.33, 1.0]), (2, [1.0, 1.0])])
def test_score_finalcals_phase_jumps(min_antennas, expected_scores):
    """PIPE-2585: a > 50 deg phase jump between consecutive phase calibrator visits gives a low spw score."""
    from pipeline.qa import hifv_scores

    ms = MagicMock()
    ms.basename = 'test.ms'
    fields = []
    for field_id, intents in ((0, {'BANDPASS'}), (1, {'PHASE'})):
        field = MagicMock()
        field.id, field.intents = field_id, intents
        fields.append(field)
    ms.fields = fields
    spws = []
    for spw_id in (0, 1):
        spw = MagicMock()
        spw.id = spw_id
        spws.append(spw)
    ms.get_spectral_windows.return_value = spws
    antennas = []
    for ant_id in (0, 1):
        antenna = MagicMock()
        antenna.id, antenna.name = ant_id, f'ea{ant_id + 1:02d}'
        antennas.append(antenna)
    ms.antennas = antennas

    # Phase calibrator (field 1) visits in scans 2 and 4: ea01 jumps 170 -> -130 deg (60 deg after wrapping)
    # in spw 0 and 40 deg in spw 1. The bandpass calibrator (field 0) jumps 90 deg but is not checked.
    rows = []
    for spw, jump in ((0, 60.0), (1, 40.0)):
        for ant in (0, 1):
            first = 170.0 if ant == 0 else 10.0
            second = first + (jump if ant == 0 else 5.0)
            rows += [(ant, spw, 1, 2, 100.0, [first] * 2, [False] * 2),
                     (ant, spw, 1, 4, 700.0, [second] * 2, [False] * 2),
                     (ant, spw, 0, 1, 10.0, [0.0] * 2, [False] * 2),
                     (ant, spw, 0, 3, 400.0, [90.0] * 2, [False] * 2)]

    with patch.object(hifv_scores.casa_tools, 'TableReader') as reader:
        _mock_gain_tables(reader, {'long.tbl': _gain_table(rows)})
        scores = qacalc.score_finalcals_phase_jumps(ms, 'long.tbl', min_antennas=min_antennas)

    assert [s.score for s in scores] == expected_scores
    assert [s.applies_to.spw for s in scores] == [{0}, {1}]
    assert [s.origin.metric_score for s in scores] == [1, 0]
    if expected_scores[0] < 1.0:
        assert scores[0].longmsg == (
            'Phase jumps > 50 deg between consecutive phase calibrator visits in spw 0 on 1 antenna(s): ea01 (60.0 deg)'
        )


@pytest.mark.parametrize('min_antennas, expected_scores', [(1, [0.33, 1.0, 1.0, 1.0]), (2, [1.0, 1.0, 1.0, 1.0])])
def test_score_finalcals_gain_amplitude_range(min_antennas, expected_scores):
    """PIPE-2585: gains outside 0.5-1.5 on >= 2/3 of a baseband's spws give a low baseband/pol score."""
    from pipeline.qa import hifv_scores

    # Two antennas, spws 0, 1 (A1C1) and 2, 3 (B1D1), two solutions per spw. Gains are 1.0 except:
    # ea01 RR is 0.4 in both A1C1 spws (bad); ea02 LL is 2.0 in one of the two B1D1 spws (1/2 < 2/3, and
    # the whole-polarization median is 1.5, not above 1.5), so B1D1 LL stays fine.
    def gain(ant, spw, pol):
        if ant == 0 and spw in (0, 1) and pol == 0:
            return 0.4
        if ant == 1 and spw == 2 and pol == 1:
            return 2.0
        return 1.0

    rows = [(ant, spw, t) for ant in (0, 1) for spw in range(4) for t in (0, 1)]
    columns = {
        'ANTENNA1': np.array([ant for ant, _, _ in rows]),
        'SPECTRAL_WINDOW_ID': np.array([spw for _, spw, _ in rows]),
        'CPARAM': np.array([[gain(ant, spw, pol) for ant, spw, _ in rows] for pol in (0, 1)],
                           dtype=complex)[:, np.newaxis, :],
        'FLAG': np.zeros((2, 1, len(rows)), dtype=bool),
    }
    with patch.object(hifv_scores.casa_tools, 'TableReader') as reader:
        _mock_gain_tables(reader, {'finalampgaincal.tbl': columns})
        scores = qacalc.score_finalcals_gain_amplitude_range(
            _mock_vla_ms_bp(nant=2), 'finalampgaincal.tbl', min_antennas=min_antennas
        )

    # one score per baseband per polarization: A1C1 RR, A1C1 LL, B1D1 RR, B1D1 LL
    assert [s.score for s in scores] == expected_scores
    assert [s.origin.metric_score for s in scores] == [1, 0, 0, 0]
    if expected_scores[0] < 1.0:
        assert scores[0].longmsg == (
            'Gain amplitudes outside 0.5-1.5 for polarization RR in K band baseband A1C1 on 1 antenna(s): '
            'ea01 (median 0.40, 2 of 2 spws out of range)'
        )
