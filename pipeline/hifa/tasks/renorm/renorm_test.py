"""Unit tests for the sparse renormalization caltable option of ``hifa_renorm`` (PIPE-2610)."""

import contextlib
import inspect
import types
from unittest.mock import MagicMock, Mock

import numpy as np
import pytest

from pipeline.extern import almarenorm
from pipeline.hifa.cli.hifa_renorm import hifa_renorm
from pipeline.hifa.tasks.renorm import qa as renorm_qa
from pipeline.hifa.tasks.renorm import renorm
from pipeline.infrastructure.launcher import Context

PARAM = 'fillcaltable'
VIS = 'uid___A002_X1_X1.ms'
CALTABLE = 'uid___A002_X1_X1.ms.hifa_renorm.s20_1.renorm.tbl'
FIELD_NAMES = ['HH_30', '04288+1802', 'IRAM04191']


def _make_inputs(**kwargs):
    """Return RenormInputs on a mock context with an explicit vis and caltable."""
    return renorm.RenormInputs(context=Mock(spec=Context), vis=VIS, caltable=CALTABLE, **kwargs)


def _make_task(inputs, monkeypatch):
    """Return a SerialRenorm whose inputs need no real MeasurementSet."""
    ms = Mock()
    ms.get_fields.side_effect = lambda field_id: [types.SimpleNamespace(name=FIELD_NAMES[field_id])]
    inputs.context.observing_run = Mock()
    inputs.context.observing_run.get_ms.return_value = ms
    monkeypatch.setattr(renorm.RenormInputs, 'to_casa_args', lambda self: {'vis': VIS})
    return renorm.SerialRenorm(inputs)


def _patch_caltable(monkeypatch, field_ids, spw_ids):
    """Make casa_tools.TableReader return the given FIELD_ID and SPECTRAL_WINDOW_ID columns."""
    columns = {'FIELD_ID': np.array(field_ids, dtype=int), 'SPECTRAL_WINDOW_ID': np.array(spw_ids, dtype=int)}

    @contextlib.contextmanager
    def fake_table_reader(name):
        assert name == CALTABLE
        table = Mock()
        table.getcol.side_effect = lambda col: columns[col]
        yield table

    monkeypatch.setattr(renorm.casa_tools, 'TableReader', fake_table_reader)


def _renorm_results(**overrides):
    """Return RenormResults for an EB whose renorm run triggered nothing."""
    kwargs = dict(
        vis=VIS,
        createcaltable=True,
        threshold=1.02,
        spw='',
        excludechan={},
        calTableCreated=True,
        stats={},
        rnstats={'invalid': {}},
        alltdm=False,
        atmAutoExclude=False,
        atmWarning={},
        atmExcludeCmd={},
        bwthreshspw={},
        caltable=CALTABLE,
        calapps=[],
    )
    kwargs.update(overrides)
    return renorm.RenormResults(**kwargs)


def test_inputs_descriptor_default_is_false():
    """Tests that sparse renorm caltables are the default."""
    assert getattr(renorm.RenormInputs, PARAM).default is False


def test_inputs_init_signature_ends_with_param():
    """Tests that RenormInputs accepts the parameter as its last argument."""
    params = inspect.signature(renorm.RenormInputs.__init__).parameters
    assert list(params)[-1] == PARAM
    assert params[PARAM].default is None


def test_cli_signature_ends_with_param():
    """Tests that the hifa_renorm CLI accepts the parameter as its last argument."""
    params = inspect.signature(hifa_renorm).parameters
    assert list(params)[-1] == PARAM
    assert params[PARAM].default is None


@pytest.mark.parametrize('kwargs, expected', [({}, False), ({PARAM: True}, True), ({PARAM: False}, False)])
def test_inputs_value_resolves(kwargs, expected):
    """Tests the resolved value with and without an explicit override."""
    assert getattr(_make_inputs(**kwargs), PARAM) is expected


@pytest.mark.parametrize('kwargs, expected', [({}, False), ({PARAM: True}, True), ({PARAM: False}, False)])
def test_prepare_forwards_param_to_alma_renorm(kwargs, expected, monkeypatch, tmp_path):
    """Tests that SerialRenorm.prepare passes the parameter, or its default, to alma_renorm."""
    monkeypatch.chdir(tmp_path)
    task = _make_task(_make_inputs(createcaltable=True, spw='16', **kwargs), monkeypatch)
    fake_alma_renorm = Mock(return_value=(False, {}, {}, False, {'N': {}}, {}))
    monkeypatch.setattr(renorm, 'alma_renorm', fake_alma_renorm)

    result = task.prepare()

    assert result.exception is None
    assert fake_alma_renorm.call_args.kwargs['fill_cal_table'] is expected


@pytest.mark.parametrize(
    'create, fill, expected_fill',
    [(True, True, True), (True, False, False), (False, True, False), (False, False, False)],
)
def test_alma_renorm_fills_only_a_created_table(create, fill, expected_fill, monkeypatch, tmp_path):
    """Tests that alma_renorm asks for a filled table only when a table is created and filling is requested."""
    fake_rn = MagicMock(tdm_only=False, rntable=str(tmp_path / 'absent.tbl'))
    monkeypatch.setattr(almarenorm, 'ACreNorm', Mock(return_value=fake_rn))

    almarenorm.alma_renorm(
        vis=VIS,
        spw=[16],
        create_cal_table=create,
        fill_cal_table=fill,
        threshold=None,
        excludechan={},
        atm_auto_exclude=False,
        bwthreshspw={},
        caltable=CALTABLE,
    )

    kwargs = fake_rn.renormalize.call_args.kwargs
    assert kwargs['createCalTable'] is create
    assert kwargs['fillTable'] is expected_fill


def test_alma_renorm_writes_a_sparse_table_by_default(monkeypatch, tmp_path):
    """Tests that alma_renorm, called without fill_cal_table, asks for a sparse table."""
    params = inspect.signature(almarenorm.alma_renorm).parameters
    assert list(params)[-1] == 'fill_cal_table'
    assert params['fill_cal_table'].default is False

    fake_rn = MagicMock(tdm_only=False, rntable=str(tmp_path / 'absent.tbl'))
    monkeypatch.setattr(almarenorm, 'ACreNorm', Mock(return_value=fake_rn))

    almarenorm.alma_renorm(
        vis=VIS,
        spw=[16],
        create_cal_table=True,
        threshold=None,
        excludechan={},
        atm_auto_exclude=False,
        bwthreshspw={},
        caltable=CALTABLE,
    )

    assert fake_rn.renormalize.call_args.kwargs['fillTable'] is False


def test_get_calapps_registers_only_fields_and_spws_present_in_a_sparse_table(monkeypatch):
    """Tests that each field is registered for exactly the spws that have rows in the table."""
    task = _make_task(_make_inputs(createcaltable=True), monkeypatch)
    # Field 0 has rows for spws 16 and 18, field 1 only for spw 18, field 2 has no rows.
    _patch_caltable(monkeypatch, field_ids=[0, 0, 1, 0], spw_ids=[18, 16, 18, 18])

    calapps = task._get_calapps(calTableCreated=True)

    assert len(calapps) == 2
    registered = {calapp.calto.field: calapp.calto.spw for calapp in calapps}
    assert registered == {'HH_30': '16,18', '04288+1802': '18'}
    for calapp in calapps:
        assert calapp.calto.vis == VIS
        assert calapp.calto.intent == 'TARGET'
        assert [calfrom.gaintable for calfrom in calapp.calfrom] == [CALTABLE]
        assert [calfrom.caltype for calfrom in calapp.calfrom] == ['tsys']


def test_get_calapps_returns_nothing_for_an_empty_sparse_table(monkeypatch):
    """Tests that a renorm table with zero rows registers no calibration."""
    task = _make_task(_make_inputs(createcaltable=True), monkeypatch)
    _patch_caltable(monkeypatch, field_ids=[], spw_ids=[])

    assert task._get_calapps(calTableCreated=True) == []


def test_merge_with_context_leaves_callibrary_untouched_without_calapps():
    """Tests that an empty renorm table never reaches the callibrary."""
    context = Mock()

    _renorm_results(calapps=[]).merge_with_context(context)

    context.callibrary.add.assert_not_called()


@pytest.mark.parametrize('table_created, expect_missing_table_score', [(True, False), (False, True)])
def test_qa_missing_table_score_depends_only_on_table_existence(table_created, expect_missing_table_score):
    """Tests the 'No cal table created' score for an EB where no target/spw exceeded the threshold.

    With sparse tables such an EB leaves an existing but empty renorm table, which must not be
    reported as missing; a table that was really not created still must be.
    """
    result = _renorm_results(
        calTableCreated=table_created,
        stats={'HH_30': {'16': {'max_rn': 1.01, 'seg_change': False}}},
        rnstats={'invalid': {'HH_30': {'16': False}}},
    )

    renorm_qa.RenormQAHandler().handle(Mock(spec=Context), result)

    shortmsgs = [score.shortmsg for score in result.qa.pool]
    assert ('No cal table created' in shortmsgs) is expect_missing_table_score
    assert 'Renormalization factor within threshold' in shortmsgs
