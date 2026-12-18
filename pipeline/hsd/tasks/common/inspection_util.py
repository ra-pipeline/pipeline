"""A utility module to handle newly generated MeasurementSets."""
from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pipeline.domain.measures as measures
import pipeline.infrastructure as infrastructure
import pipeline.infrastructure.tablereader as tablereader
from pipeline.domain.singledish import MSReductionGroupDesc
from pipeline.domain.spectralwindow import find_matching_spws
from pipeline.infrastructure import casa_tools
from pipeline.infrastructure.utils import relative_path

from ... import heuristics

if TYPE_CHECKING:
    from pipeline.domain import MeasurementSet, ObservingRun, SpectralWindow

LOG = infrastructure.logging.get_logger(__name__)


def generate_ms(name: str, ref_ms: MeasurementSet) -> MeasurementSet:
    """
    Generate MeasurementSet (MS) domain object of a new MS.

    This method generate a new MS domain object of a give name and transfer
    some information from the reference MS.
    The following MS information is copied from the reference MS to new MS
    assuming metadata indices are the same between new and reference MS:
    session, origin_ms, observing_pattern, calibration_strategy,
    is_known_eph_obj

    Args:
        name: The name of new MS
        ref_ms: The reference MS domain object from which information is
            transferred from.

    Returns:
        An MS domain object of the new MS.
    """
    # Check for existence of the output vis.
    if not os.path.exists(name):
        raise ValueError('Could not find {}'.format(os.path.basename(name)))

    # Import the new measurement set.
    to_import = relative_path(name)
    observing_run = tablereader.ObservingRunReader.get_observing_run(to_import)
    assert len(observing_run.measurement_sets) == 1

    # Transfer information from the source measurement set. The assumption is
    # that IDs would not change between ref and new MSes.
    new_ms = observing_run.measurement_sets[0]
    LOG.debug('Setting session to %s for %s', ref_ms.session, new_ms.basename)
    new_ms.session = ref_ms.session
    LOG.debug('Setting origin_ms.')
    new_ms.origin_ms = ref_ms.origin_ms
    LOG.debug('Setting observing_pattern, calibration_strategy and beam_size.')
    new_ms.observing_pattern = ref_ms.observing_pattern
    new_ms.calibration_strategy = ref_ms.calibration_strategy
    set_beam_size(new_ms)
    if hasattr(ref_ms, 'k2jy_factor'):
        LOG.debug('Copying k2jy_factor.')
        new_ms.k2jy_factor = ref_ms.k2jy_factor
    LOG.debug('Copying flags of ephemeris objects')
    __transfer_ephemeris_flag(new_ms, ref_ms)
    LOG.debug('Copying deviation mask.')
    if hasattr(ref_ms, 'deviation_mask'):
        new_ms.deviation_mask = ref_ms.deviation_mask
    LOG.debug('Copying org_direction')
    for f in ref_ms.fields:
        if hasattr(f.source, 'org_direction'):
            field = new_ms.get_fields(field_id = f.id)[0]
            if field.name == f.name:
                field.source.org_direction = f.source.org_direction

    return new_ms

def __transfer_ephemeris_flag(new_ms: MeasurementSet, ref_ms: MeasurementSet):
    """
    Copy is_known_eph_obj and is_eph_obj from ref_ms to new_ms.

    Args:
        new_ms: The new MS domain object from which information is
            transferred to.
        ref_ms: The reference MS domain object from which information is
            transferred from.
    """
    for f in new_ms.fields:
        ref_f = ref_ms.get_fields(field_id=f.id)[0]
        assert ref_f.source.name == f.source.name
        f.source.is_known_eph_obj = ref_f.source.is_known_eph_obj
        f.source.is_eph_obj = ref_f.source.is_eph_obj

def set_beam_size(ms: MeasurementSet):
    """
    set beam size of each antenna and spwctral window pair to MS domain object.

    The beam size of each spectral window in MS is set as an attribute, 'beam_sizes'.
    The beam_sizes is a dictionary in the form beam_sizes[antenna ID][spw ID].

    Args:
        ms: An MS domain object to calculate and set beam size
    """
    beam_size_heuristic = heuristics.SingleDishBeamSize()
    beam_sizes = {}
    for antenna in ms.antennas:
        diameter = antenna.diameter
        antenna_id = antenna.id
        beam_size_for_antenna = {}
        for spw in ms.spectral_windows:
            spw_id = spw.id
            center_frequency = float(spw.centre_frequency.convert_to(measures.FrequencyUnits.GIGAHERTZ).value)
            beam_size = beam_size_heuristic(diameter=diameter, frequency=center_frequency)
            beam_size_quantity = casa_tools.quanta.quantity(beam_size, 'arcsec')
            beam_size_for_antenna[spw_id] = beam_size_quantity
        beam_sizes[antenna_id] = beam_size_for_antenna
    ms.beam_sizes = beam_sizes

def merge_reduction_group(observing_run: ObservingRun,
                          reduction_group: dict[int, MSReductionGroupDesc]):
    """
    Merge a reduction group description to observing_run in context.

    Arg:
        observing_run: An ObservingRun associated with a context.
        reduction_group: A reduction group dictionary to merge. Key of
            dictionary are group IDs and values are reduction group
            descriptions.
    """
    # merge reduction group
    for myid, mydesc in reduction_group.items():
        matched_id = -1
        for group_id, group_desc in observing_run.ms_reduction_group.items():
            if group_desc == mydesc:
                LOG.info('merge input group %s to group %s' % (myid, group_id))
                matched_id = group_id
                LOG.info('number of members before merge: %s' % (len(group_desc)))
                group_desc.merge(mydesc)
                LOG.info('number of members after merge: %s' % (len(group_desc)))
        if matched_id == -1:
            LOG.info('add new group')
            key = len(observing_run.ms_reduction_group)
            observing_run.ms_reduction_group[key] = mydesc

def inspect_reduction_group(ms: MeasurementSet) -> dict[int, MSReductionGroupDesc]:
    """Inspect MS and define Reduction Group Description of the MS.

    Args:
        ms: An MS domain object to inspect.

    Returns:
        A dictionary of reduction group ID (key) and reduction group
        description (value).
    """
    reduction_group: dict[int, MSReductionGroupDesc] = {}
    group_entries: dict[int, tuple[SpectralWindow, str]] = {}
    science_windows = ms.get_spectral_windows(science_windows_only=True)
    if hasattr(ms, 'calibration_strategy'):
        field_list = ms.calibration_strategy['field_strategy'].keys()
    else:
        field_list = [f.id for f in ms.get_fields(intent='TARGET')]
    for field_id in field_list:
        fields = ms.get_fields(field_id)
        assert len(fields) == 1
        field = fields[0]
        field_name = field.name
        for spw in science_windows:
            spw_name = spw.name
            nchan = spw.num_channels
            min_frequency = float(spw.min_frequency.to_units(measures.FrequencyUnits.HERTZ))
            max_frequency = float(spw.max_frequency.to_units(measures.FrequencyUnits.HERTZ))
            if len(spw_name) == 0:
                LOG.warning(
                    'Creating reduction group by frequency overlap. This may not be proper if observation dates '
                    'extend over long period.'
                )

            field_groups = [
                (group_key, group_spw)
                for group_key, (group_spw, group_field_name) in group_entries.items()
                if group_field_name == field_name
            ]
            matched_spws = find_matching_spws(spw, [group_spw for _, group_spw in field_groups])
            if not matched_spws:
                # Add new group
                key = len(reduction_group)
                group_entries[key] = (spw, field_name)
                newgroup = MSReductionGroupDesc(
                    spw_name=spw_name,
                    min_frequency=min_frequency,
                    max_frequency=max_frequency,
                    nchan=nchan,
                    field=field,
                )
                reduction_group[key] = newgroup
            else:
                matched_spw = matched_spws[0]
                key = next(group_key for group_key, group_spw in field_groups if group_spw is matched_spw)
            ### Check existance of antenna, spw, field combination in MS
            ddid = ms.get_data_description(spw=spw)
            with casa_tools.TableReader(ms.name) as tb:
                subtb = tb.query('DATA_DESC_ID==%d && FIELD_ID==%d' % (ddid.id, field.id),
                                 columns='ANTENNA1')
                valid_antid = set(subtb.getcol('ANTENNA1'))
                subtb.close()
            for ant_id in valid_antid:
                reduction_group[key].add_member(ms, ant_id, spw.id, field_id)

    return reduction_group
