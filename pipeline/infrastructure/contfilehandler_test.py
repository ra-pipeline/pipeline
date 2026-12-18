from unittest.mock import MagicMock, Mock, patch

import numpy
import pytest

from .. import domain
from ..domain import measures, observingrun, spectralwindow
from . import casa_tools
from . import contfilehandler

cont_ranges_test_params = (
    {
        'fields': {
            'helms30': {
                '0': {
                    'spwname': 'X339408637#ALMA_RB_06#BB_1#SW-01#FULL_RES',
                    'flags': ['ALLCONT'],
                    'ranges': [{'range': (214.4892469235, 216.2235771905), 'refer': 'LSRK'}],
                }
            }
        },
        'version': 3,
    },
)


class mock_spw:
    def __init__(self, frame):
        self.frame = frame


class mock_ms:
    def __init__(self, name):
        self.name = name
        self.spw_topo = mock_spw('TOPO')

    def get_spectral_windows(self):
        return [self.spw_topo]


to_ms_frame_test_params = (
    (
        '214.5.0~215.5GHz;215.6~216.1GHz LSRK',
        [casa_tools.utils.resolve('pl-unittest/uid___A002_Xc46ab2_X15ae_repSPW_spw16_17_small.ms')],
        ['3'],
        '0',
        Mock(
            spec=domain.ObservingRun,
            **{
                'virtual2real_spw_id.return_value': 0,
                'get_ms.return_value': mock_ms('uid___A002_Xc46ab2_X15ae_repSPW_spw16_17_small.ms'),
            },
        ),
        (
            ['214.4948696490~215.5104946490GHz;215.6042446490~216.1198696490GHz TOPO'],
            ['55~119;16~48'],
            {'unit': 'GHz', 'value': 1.5},
            'TOPO',
        ),
    ),
    (
        '230.4~230.7GHz;231.5~231.6GHz;232.3~232.4GHz SOURCE',
        [casa_tools.utils.resolve('pl-unittest/uid___A002_Xcfc232_X2eda_test.ms')],
        ['3'],
        18,
        Mock(
            spec=domain.ObservingRun,
            **{
                'virtual2real_spw_id.return_value': 18,
                'get_ms.return_value': mock_ms('uid___A002_Xcfc232_X2eda_test.ms'),
            },
        ),
        (
            ['230.4733757345~230.7038444845GHz;231.5026726095~231.6042351095GHz;232.3024772970~232.4040397970GHz TOPO'],
            ['0~235;1054~1157;1873~1976'],
            {'unit': 'GHz', 'value': 0.5},
            'TOPO',
        ),
    ),
)


@pytest.mark.parametrize('result', cont_ranges_test_params)
def test_cont_ranges(result):
    """
    Test ContFileHandler::cont_ranges
    """

    cfh = contfilehandler.ContFileHandler(casa_tools.utils.resolve('pl-unittest/cont.dat'))
    assert cfh.cont_ranges == result


@pytest.mark.parametrize('selection, msnames, fields, spw_id, observing_run, result', to_ms_frame_test_params)
def test_to_ms_frame(selection, msnames, fields, spw_id, observing_run, result):
    """
    Test ContFileHandler::to_ms_frame()
    """

    cfh = contfilehandler.ContFileHandler(casa_tools.utils.resolve('pl-unittest/cont.dat'))
    assert cfh.to_ms_frame(selection, msnames, fields, spw_id, observing_run) == result


class _StubField:
    def __init__(self, field_id: int, name: str):
        self.id = field_id
        self.name = name


class _StubSpw:
    def __init__(self, spw_id: int, min_ghz: float, max_ghz: float, frame: str = 'TOPO'):
        self.id = spw_id
        self.frame = frame
        self.min_frequency = measures.Frequency(min_ghz, measures.FrequencyUnits.GIGAHERTZ)
        self.max_frequency = measures.Frequency(max_ghz, measures.FrequencyUnits.GIGAHERTZ)


class _StubMS:
    def __init__(self, name: str, spws: list[_StubSpw], fields: list[_StubField]):
        self.name = name
        self.basename = name
        self._spws = spws
        self.fields = fields

    def get_spectral_windows(self, science_windows_only: bool = True) -> list[_StubSpw]:
        return list(self._spws)

    def get_spectral_window(self, spw_id: int) -> _StubSpw:
        for spw in self._spws:
            if spw.id == spw_id:
                return spw
        raise KeyError(spw_id)


def test_to_ms_frame_n_to_1_multi_spw_and_partial_overlap(tmp_path):
    """to_ms_frame iterates all mapped real SPWs and skips non-overlapping ranges cleanly."""
    cont_file = tmp_path / 'cont.dat'
    cont_file.write_text(
        'Field: TARGET_A\n\n'
        'SpectralWindow: 0 X100001#X111111#ALMA_RB_06#BB_1#SW-01#FULL_RES\n'
        '230.1000000000~230.4000000000GHz LSRK\n'
        '231.2000000000~231.6000000000GHz LSRK\n'
    )

    ms = _StubMS(
        'uid___A002_X000000_X000.ms',
        [_StubSpw(16, 230.0, 231.0), _StubSpw(17, 231.0, 232.0)],
        [_StubField(0, 'TARGET_A')],
    )
    obs_run = Mock(spec=observingrun.ObservingRun)
    obs_run.get_ms.return_value = ms
    obs_run.virtual2real_spw_ids.return_value = [16, 17]

    def fake_advisechansel(**kwargs):
        if kwargs.get('getfreqrange'):
            spw_str, chan_str = kwargs['spwselection'].split(':')
            if spw_str == '16':
                return {'freqstart': {'value': 230.1, 'unit': 'GHz'}, 'freqend': {'value': 230.4, 'unit': 'GHz'}}
            return {'freqstart': {'value': 231.2, 'unit': 'GHz'}, 'freqend': {'value': 231.6, 'unit': 'GHz'}}

        spw_id = int(kwargs['spwselection'])
        fstart = kwargs['freqstart']
        # Range 230.1-230.4 GHz hits only SPW 16; 231.2-231.6 GHz hits only SPW 17.
        if spw_id == 16 and fstart < 231.0e9:
            return {'spw': numpy.array([16]), 'start': numpy.array([10]), 'nchan': numpy.array([30])}
        if spw_id == 17 and fstart >= 231.0e9:
            return {'spw': numpy.array([17]), 'start': numpy.array([20]), 'nchan': numpy.array([40])}
        return {
            'spw': numpy.array([], dtype=int),
            'start': numpy.array([], dtype=int),
            'nchan': numpy.array([], dtype=int),
        }

    with patch('pipeline.infrastructure.contfilehandler.casa_tools') as mock_casa:
        mock_casa.quanta.convert.side_effect = lambda val, unit: (
            {'value': float(val[:-3]) * 1e9} if isinstance(val, str) and val.endswith('GHz') else val
        )
        mock_casa.quanta.getvalue.side_effect = lambda q: numpy.array([q['value']])
        mock_casa.quanta.sub.return_value = {'value': 0.0, 'unit': 'GHz'}
        mock_casa.quanta.add.return_value = {'value': 0.7, 'unit': 'GHz'}
        mock_casa.synthesisutils.advisechansel.side_effect = fake_advisechansel

        cfh = contfilehandler.ContFileHandler(str(cont_file))
        freqs, chans, _, frame = cfh.to_ms_frame(
            '230.1~230.4GHz;231.2~231.6GHz LSRK',
            [ms.name],
            ['0'],
            0,
            obs_run,
        )

    assert frame == 'TOPO'
    assert chans == ['10~39;20~59']
    assert freqs == ['230.1000000000~230.4000000000GHz;231.2000000000~231.6000000000GHz TOPO']


def test_contfile_to_spwsel_n_to_1_and_skips_empty_fields(tmp_path):
    """contfile_to_spwsel expands N-to-1 SPWs, clips ranges, and skips NONE-only fields."""
    cont_file = tmp_path / 'cont.dat'
    cont_file.write_text(
        'Field: TARGET_A\n\n'
        'SpectralWindow: 0 X100001#X111111#ALMA_RB_06#BB_1#SW-01#FULL_RES\n'
        '230.1000000000~230.4000000000GHz TOPO\n'
        '230.8000000000~231.3000000000GHz TOPO\n\n'
        'Field: TARGET_NONE\n\n'
        'SpectralWindow: 0 X100001#X111111#ALMA_RB_06#BB_1#SW-01#FULL_RES\n'
        'NONE\n'
    )

    with patch('pipeline.domain.spectralwindow.casa_tools') as mock_spw_casa:
        mock_spw_casa.quanta.convertfreq.return_value = {'value': 230e9, 'unit': 'Hz'}
        mock_spw_casa.quanta.getvalue.return_value = numpy.array([230e9])

        def make_real_spw(spw_id: int, name: str, min_ghz: float, max_ghz: float, spectralspec: str):
            width_hz = (max_ghz - min_ghz) * 1e9 / 4
            chan_freqs = min_ghz * 1e9 + (numpy.arange(4) + 0.5) * width_hz
            chan_widths = numpy.full(4, width_hz)
            return spectralwindow.SpectralWindow(
                spw_id=spw_id,
                name=name,
                spw_type='TDM',
                bandwidth=(max_ghz - min_ghz) * 1e9,
                ref_freq={'m0': {'value': 230.0, 'unit': 'GHz'}, 'refer': 'TOPO'},
                mean_freq=0.5 * (min_ghz + max_ghz) * 1e9,
                chan_freqs=chan_freqs,
                chan_widths=chan_widths,
                chan_effective_bws=chan_widths,
                sideband=1,
                baseband=1,
                receiver=None,
                freq_lo=None,
                spectralspec=spectralspec,
                grouping_id='X100001',
            )

        spw_ref = make_real_spw(0, 'X100001#X111111#ALMA_RB_06#BB_1#SW-01#FULL_RES', 230.0, 232.0, 'X111111')
        spw_16 = make_real_spw(16, 'X100001#X999999#ALMA_RB_06#BB_1#SW-01#FULL_RES', 230.0, 231.0, 'X999999')
        spw_17 = make_real_spw(17, 'X100001#X888888#ALMA_RB_06#BB_1#SW-01#FULL_RES', 231.0, 232.0, 'X888888')

    ms_ref = MagicMock()
    ms_ref.name = 'uid___A002_X000000_X000.ms'
    ms_ref.basename = 'uid___A002_X000000_X000.ms'
    ms_ref.data_types_per_source_and_spw = {}
    ms_ref.get_spectral_windows.return_value = [spw_ref]
    ms_ref.get_spectral_window.return_value = spw_ref

    ms_split = MagicMock()
    ms_split.name = 'uid___A002_X000000_X001.ms'
    ms_split.basename = 'uid___A002_X000000_X001.ms'
    ms_split.data_types_per_source_and_spw = {}
    ms_split.fields = [_StubField(0, 'TARGET_A'), _StubField(1, 'TARGET_NONE')]
    ms_split.get_spectral_windows.return_value = [spw_16, spw_17]
    ms_split.get_spectral_window.side_effect = lambda sid: {16: spw_16, 17: spw_17}[sid]

    with patch('pipeline.domain.observingrun.utils.get_epoch_as_datetime'):
        obs_run = observingrun.ObservingRun()
        obs_run.add_measurement_set(ms_ref)
        obs_run.measurement_sets.append(ms_split)

    context = Mock(observing_run=obs_run)

    with patch('pipeline.infrastructure.contfilehandler.casa_tools') as mock_casa:
        mock_casa.quanta.convert.side_effect = lambda val, unit: {'value': float(val[:-3])}
        fielddict = contfilehandler.contfile_to_spwsel(ms_split.name, context, contfile=str(cont_file))

    assert fielddict == {
        'TARGET_A': '16:230.1~230.4GHz;230.8000000000~231.0000000000GHz,17:231.0000000000~231.3000000000GHz'
    }
