"""Tests for SpectralWindow domain object and SPW matching helpers."""

from __future__ import annotations

from unittest.mock import patch

import numpy
import pytest

from pipeline.domain import spectralwindow
from pipeline.domain.measures import Frequency, FrequencyUnits

# Minimal SpectralWindow constructor arguments.
_NCHAN = 4
_REF_FREQ = {'m0': {'value': 1.0, 'unit': 'GHz'}, 'refer': 'LSRK'}
_CHAN_FREQS = numpy.array([100.0e9, 100.1e9, 100.2e9, 100.3e9])
_CHAN_WIDTHS = numpy.array([15625000.0] * _NCHAN)
_CHAN_EFFECTIVE_BWS = numpy.array([15625000.0] * _NCHAN)
_CHAN_RESOLUTIONS = numpy.array([31250000.0] * _NCHAN)


@pytest.fixture
def mock_casa_tools():
    """Mock casa_tools.quanta, which requires a live CASA environment."""
    with patch('pipeline.domain.spectralwindow.casa_tools') as mock:
        mock.quanta.convertfreq.return_value = {'value': 100e9, 'unit': 'Hz'}
        mock.quanta.getvalue.return_value = numpy.array([100e9])
        yield mock


def _make_spw(
    mock_casa_tools,
    *,
    spw_id: int = 0,
    name: str = 'test_spw',
    min_freq_hz: float = 100.0e9,
    max_freq_hz: float = 102.0e9,
    nchan: int = _NCHAN,
    grouping_id: str | None = None,
    spectralspec: str | None = None,
    chan_resolutions: numpy.ndarray | None = None,
) -> spectralwindow.SpectralWindow:
    chan_width = (max_freq_hz - min_freq_hz) / nchan if nchan > 0 else 0.0
    chan_freqs = min_freq_hz + (numpy.arange(nchan) + 0.5) * chan_width
    chan_widths = numpy.full(nchan, chan_width)
    return spectralwindow.SpectralWindow(
        spw_id=spw_id,
        name=name,
        spw_type='TDM',
        bandwidth=max_freq_hz - min_freq_hz,
        ref_freq=_REF_FREQ,
        mean_freq=0.5 * (min_freq_hz + max_freq_hz),
        chan_freqs=chan_freqs,
        chan_widths=chan_widths,
        chan_effective_bws=chan_widths,
        sideband=1,
        baseband=1,
        receiver=None,
        freq_lo=None,
        spectralspec=spectralspec,
        grouping_id=grouping_id,
        chan_resolutions=chan_resolutions,
    )


def test_resolution_returns_frequency_when_set(mock_casa_tools):
    """spw.resolution returns a Frequency when chan_resolutions is provided."""
    spw = _make_spw(mock_casa_tools, chan_resolutions=_CHAN_RESOLUTIONS)
    assert spw.resolution == Frequency(31250000.0, FrequencyUnits.HERTZ)


def test_resolution_returns_none_when_absent(mock_casa_tools):
    """spw.resolution returns None when chan_resolutions is not provided."""
    spw = _make_spw(mock_casa_tools)
    assert spw.resolution is None


@pytest.mark.parametrize(
    ('name1', 'name2', 'expected'),
    [
        ('ALMA_RB_03#BB_1#SW-01#FULL_RES', 'X425992413#ALMA_RB_03#BB_1#SW-01#FULL_RES', True),
        (
            'X870829884#ALMA_RB_03#BB_1#SW-01#FULL_RES',
            'X127/X45069401/X3370#X870829884#ALMA_RB_03#BB_1#SW-01#FULL_RES',
            True,
        ),
        (
            'X100001#X900000004#ALMA_RB_06#BB_1#SW-01#FULL_RES',
            'X100001#X900000099#ALMA_RB_06#BB_1#SW-01#FULL_RES',
            False,
        ),
        ('spw_0', 'spw_1', False),
    ],
)
def test_match_spw_basename(name1: str, name2: str, expected: bool):
    """match_spw_basename matches shared suffix across naming conventions."""
    assert spectralwindow.match_spw_basename(name1, name2) is expected


@pytest.mark.parametrize(('name1', 'name2'), [('', 'ALMA_RB_03#BB_1#SW-01#FULL_RES'), ('spw0', 'spw_0')])
def test_match_spw_basename_short_name_raises(name1: str, name2: str):
    """match_spw_basename raises ValueError for names shorter than 5 characters."""
    with pytest.raises(ValueError, match='too short'):
        spectralwindow.match_spw_basename(name1, name2)


def test_match_spw_by_coverage_overlap_and_nchan(mock_casa_tools):
    """match_spw_by_coverage enforces fraction threshold and optional nchan equality."""
    spw1 = _make_spw(mock_casa_tools, min_freq_hz=100.0e9, max_freq_hz=102.0e9, nchan=128)
    # 0.5% shift -> overlap 1.99e9 / union 2.01e9 = 0.990049... >= 0.99
    spw_close = _make_spw(mock_casa_tools, min_freq_hz=100.01e9, max_freq_hz=102.01e9, nchan=128)
    # 5% shift -> overlap 1.90e9 / union 2.10e9 = 0.9047... < 0.99
    spw_shifted = _make_spw(mock_casa_tools, min_freq_hz=100.1e9, max_freq_hz=102.1e9, nchan=128)
    spw_diff_nchan = _make_spw(mock_casa_tools, min_freq_hz=100.0e9, max_freq_hz=102.0e9, nchan=64)

    assert spectralwindow.match_spw_by_coverage(spw1, spw_close) is True
    assert spectralwindow.match_spw_by_coverage(spw1, spw_shifted) is False
    assert spectralwindow.match_spw_by_coverage(spw1, spw_diff_nchan, match_nchan=True) is False
    assert spectralwindow.match_spw_by_coverage(spw1, spw_diff_nchan, match_nchan=False) is True


def test_match_spw_by_coverage_invalid_fraction(mock_casa_tools):
    """match_spw_by_coverage, match_spw, and find_matching_spws validate fraction bounds."""
    spw1 = _make_spw(mock_casa_tools)
    with pytest.raises(ValueError, match='overlap fraction'):
        spectralwindow.match_spw_by_coverage(spw1, spw1, fraction=0.0)
    with pytest.raises(ValueError, match='overlap fraction'):
        spectralwindow.match_spw_by_coverage(spw1, spw1, fraction=1.1)
    with pytest.raises(ValueError, match='overlap fraction'):
        spectralwindow.match_spw(spw1, spw1, coverage_fraction=0.0)
    with pytest.raises(ValueError, match='overlap fraction'):
        spectralwindow.find_matching_spws(spw1, [spw1], coverage_fraction=1.5)


def test_match_spw_by_coverage_zero_width_returns_false(mock_casa_tools):
    """Degenerate zero-width SPWs return False instead of dividing by zero."""
    spw_zero = _make_spw(mock_casa_tools, min_freq_hz=100.0e9, max_freq_hz=100.0e9, nchan=1)
    assert spectralwindow.match_spw_by_coverage(spw_zero, spw_zero) is False


def test_match_spw_tier1_preserves_basename_behavior(mock_casa_tools):
    """Tier 1 basename match succeeds even when frequencies do not overlap."""
    spw1 = _make_spw(
        mock_casa_tools,
        name='X870829884#ALMA_RB_03#BB_1#SW-01#FULL_RES',
        min_freq_hz=100.0e9,
        max_freq_hz=102.0e9,
    )
    spw2 = _make_spw(
        mock_casa_tools,
        name='X100001#X870829884#ALMA_RB_03#BB_1#SW-01#FULL_RES',
        min_freq_hz=110.0e9,
        max_freq_hz=112.0e9,
    )
    assert spectralwindow.match_spw(spw1, spw2) is True


def test_match_spw_tier2_cycle12_grouping_id(mock_casa_tools):
    """Tier 2 matches Cycle 12+ SPWs with same grouping_id and baseband/subwindow suffix."""
    spw1 = _make_spw(
        mock_casa_tools,
        name='X100001#X900000004#ALMA_RB_06#BB_1#SW-01#FULL_RES',
        grouping_id='X100001',
        spectralspec='X900000004',
        min_freq_hz=230.0e9,
        max_freq_hz=232.0e9,
    )
    spw2_same_subwindow = _make_spw(
        mock_casa_tools,
        name='X100001#X900000099#ALMA_RB_06#BB_1#SW-01#FULL_RES',
        grouping_id='X100001',
        spectralspec='X900000099',
        min_freq_hz=230.0e9,
        max_freq_hz=232.0e9,
    )
    # Different BB_2 suffix in the same grouping_id must not match even at identical frequency.
    spw2_diff_bb = _make_spw(
        mock_casa_tools,
        name='X100001#X900000099#ALMA_RB_06#BB_2#SW-01#FULL_RES',
        grouping_id='X100001',
        spectralspec='X900000099',
        min_freq_hz=230.0e9,
        max_freq_hz=232.0e9,
    )
    assert spectralwindow.match_spw(spw1, spw2_same_subwindow) is True
    assert spectralwindow.match_spw(spw1, spw2_diff_bb) is False


def test_match_spw_same_spectralspec_different_bb_does_not_collapse(mock_casa_tools):
    """Distinct basebands within the same SpectralSpec do not falsely match via coverage."""
    spw1 = _make_spw(
        mock_casa_tools,
        spw_id=0,
        name='X900000004#ALMA_RB_06#BB_1#SW-01#FULL_RES',
        spectralspec='X900000004',
        min_freq_hz=230.0e9,
        max_freq_hz=232.0e9,
    )
    spw2 = _make_spw(
        mock_casa_tools,
        spw_id=1,
        name='X900000004#ALMA_RB_06#BB_2#SW-01#FULL_RES',
        spectralspec='X900000004',
        min_freq_hz=230.0e9,
        max_freq_hz=232.0e9,
    )
    assert spectralwindow.match_spw(spw1, spw2) is False


def test_match_spw_tier3_coverage_fallback(mock_casa_tools):
    """Tier 3 matches empty names, short names, and cross-MOUS/GOUS overlapping SPWs."""
    # Empty SPW names (e.g. single-dish without SPW name)
    spw_empty1 = _make_spw(mock_casa_tools, name='', min_freq_hz=115.0e9, max_freq_hz=115.5e9, nchan=64)
    spw_empty2 = _make_spw(mock_casa_tools, name='', min_freq_hz=115.0e9, max_freq_hz=115.5e9, nchan=64)
    assert spectralwindow.match_spw(spw_empty1, spw_empty2) is True

    # Cross-MOUS Cycle 3-11 (no grouping_id, different spectralspec)
    spw_c11_a = _make_spw(
        mock_casa_tools,
        name='X111111#ALMA_RB_06#BB_1#SW-01#FULL_RES',
        spectralspec='X111111',
        min_freq_hz=230.0e9,
        max_freq_hz=232.0e9,
        nchan=128,
    )
    spw_c11_b = _make_spw(
        mock_casa_tools,
        name='X222222#ALMA_RB_06#BB_1#SW-01#FULL_RES',
        spectralspec='X222222',
        min_freq_hz=230.0e9,
        max_freq_hz=232.0e9,
        nchan=128,
    )
    assert spectralwindow.match_spw(spw_c11_a, spw_c11_b) is True


def test_find_matching_spws_tier_precedence(mock_casa_tools):
    """find_matching_spws prefers higher-priority tiers over coverage-only candidates."""
    source = _make_spw(
        mock_casa_tools,
        spw_id=0,
        name='X100001#X900000004#ALMA_RB_06#BB_1#SW-01#FULL_RES',
        grouping_id='X100001',
        spectralspec='X900000004',
        min_freq_hz=230.0e9,
        max_freq_hz=232.0e9,
        nchan=128,
    )
    tier2_candidate = _make_spw(
        mock_casa_tools,
        spw_id=10,
        name='X100001#X900000099#ALMA_RB_06#BB_1#SW-01#FULL_RES',
        grouping_id='X100001',
        spectralspec='X900000099',
        min_freq_hz=230.0e9,
        max_freq_hz=232.0e9,
        nchan=128,
    )
    tier3_candidate = _make_spw(
        mock_casa_tools,
        spw_id=20,
        name='X300003#X800000001#ALMA_RB_06#BB_1#SW-01#FULL_RES',
        grouping_id='X300003',
        spectralspec='X800000001',
        min_freq_hz=230.0e9,
        max_freq_hz=232.0e9,
        nchan=128,
    )

    assert spectralwindow.find_matching_spws(source, [tier3_candidate, tier2_candidate]) == [tier2_candidate]
    assert spectralwindow.find_matching_spws(source, [tier3_candidate]) == [tier3_candidate]
    assert spectralwindow.find_matching_spws(source, []) == []
