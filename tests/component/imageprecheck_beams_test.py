"""Component test of the hifa_imageprecheck beams against makePSF."""

import os

import pytest

from pipeline.h.cli import h_init
from pipeline.h.cli.utils import get_context
from pipeline.hif.heuristics import imageparams_factory
from pipeline.hifa.cli import hifa_importdata
from pipeline.hifa.heuristics.imageprecheck import ImagePreCheckHeuristics
from pipeline.hifa.tasks.imageprecheck.imageprecheck import ImagePreCheckInputs
from pipeline.infrastructure import casa_tools


@pytest.mark.importdata
def test_imageprecheck_beams_match_makepsf(tmp_path, monkeypatch):
    """Beams from one weight-density pass agree with one makePSF per robust value.

    Dataset(s):                 uid___A002_Xc46ab2_X15ae_repSPW_spw16_17_small_target.ms
    Task(s):                    hifa_importdata
    """
    monkeypatch.chdir(tmp_path)
    vis = casa_tools.utils.resolve(
        os.path.join('pl-unittest', 'uid___A002_Xc46ab2_X15ae_repSPW_spw16_17_small_target.ms')
    )
    h_init(weblog=False)
    hifa_importdata(vis=vis, datacolumns={'data': 'regcal_contline'})
    context = get_context()

    heuristics = imageparams_factory.ImageParamsHeuristicsFactory().getHeuristics(
        vislist=[ms.name for ms in context.observing_run.measurement_sets],
        spw='',
        observing_run=context.observing_run,
        proj_params=context.project_performance_parameters,
        imaging_mode='ALMA',
    )
    _, field, repr_spw, *_ = heuristics.representative_target()
    cont_spw = ','.join(map(str, sorted(context.observing_run.virtual_science_spw_ids)))
    robusts = [0.0, 0.5, 1.0, 2.0]

    for spw in (str(repr_spw), cont_spw):
        new = ImagePreCheckHeuristics(ImagePreCheckInputs(context)).synthesized_beams(heuristics, field, spw, robusts)
        for robust in robusts:
            old, _ = heuristics.synthesized_beam([(field, 'TARGET')], spw, robust=robust, force_calc=True, shift=True)
            for axis in ('major', 'minor'):
                assert new[robust][axis]['value'] == pytest.approx(old[axis]['value'], rel=0.05), (spw, robust, axis)
