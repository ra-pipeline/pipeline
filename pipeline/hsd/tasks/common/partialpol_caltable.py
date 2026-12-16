from __future__ import annotations

import itertools

import numpy as np

import pipeline.infrastructure.casa_tools as casa_tools
import pipeline.infrastructure.logging as logging

LOG = logging.get_logger(__name__)


def get_partialpol_commands_caltable(caltable: str) -> list[str]:
    """Get partialpol flagging commands for caltable.

    Args:
        caltable: The name of the caltable to flag.

    Returns:
        A list of commands to flag the caltable.
    """
    cmds = []

    antennas, spws, fields = _get_metadata_from_caltable(caltable)

    with casa_tools.TableReader(caltable) as tb:
        for a, s, f in itertools.product(antennas, spws, fields):
            time_unit = tb.getcolkeyword("TIME", "QuantumUnits")[0]
            interval_unit = tb.getcolkeyword("INTERVAL", "QuantumUnits")[0]
            taql = "&&".join([
                f"ANTENNA1 == {a}",
                f"FIELD_ID == {f}",
                f"SPECTRAL_WINDOW_ID == {s}"
            ])
            selected = tb.query(taql)
            try:
                if selected.nrows() == 0:
                    # no data for this combination, skip
                    continue

                # shape of the array should be (npol, nchan, nrow)
                flag = selected.getcol("FLAG")

                # check if partially flagged data exists
                partialpol_rows = _get_partialpol_rows(flag)
                if len(partialpol_rows) == 0:
                    # no partially flagged data, skip
                    continue

                # generate the flagging commands for this combination
                time = selected.getcol("TIME")[partialpol_rows]
                interval = selected.getcol("INTERVAL")[partialpol_rows]
                timerange = _generate_timerange(
                    time, interval, time_unit, interval_unit
                )

                cmd = f"field={f} spw={s} antenna={a} timerange='{timerange}' reason='partialpol_caltable'"
                cmds.append(cmd)
            finally:
                selected.close()

    return cmds


def _get_metadata_from_caltable(caltable: str) -> tuple[list[int], list[int], list[int]]:
    """Get the unique antennas, spws, and fields from the caltable.

    Args:
        caltable: The name of the caltable to query.
    Returns:
        A tuple of three lists: antennas, spws, and fields.
    """
    with casa_tools.TableReader(caltable) as tb:
        antennas = np.unique(tb.getcol("ANTENNA1")).tolist()
        spws = np.unique(tb.getcol("SPECTRAL_WINDOW_ID")).tolist()
        fields = np.unique(tb.getcol("FIELD_ID")).tolist()

    return antennas, spws, fields


def _get_partialpol_rows(flag: np.ndarray) -> np.ndarray:
    """Get the rows that have partially flagged data.

    Args:
        flag: The flag array from the caltable.
    Returns:
        An array of row indices that have partially flagged data.
    """
    pol_axis = 0
    chan_axis = 1
    num_pol = flag.shape[pol_axis]
    if num_pol == 1:
        # this flagging doesn't apply single polarization data
        return []

    # count number of flagged polarizations
    num_flagged = np.count_nonzero(flag, axis=pol_axis)

    # find rows containing partialpol data
    # NB: pol axis is collapsed so target axis is chan_axis - 1
    partialpol_rows = np.where(
        np.logical_and(
            # row is not fully flagged
            np.any(num_flagged < 2, axis=chan_axis - 1),
            # all channels meet partialpol condition
            np.all(0 < num_flagged, axis=chan_axis - 1)
        )
    )[0].tolist()
    LOG.info("Found %d rows with partially flagged data", len(partialpol_rows))
    LOG.info(partialpol_rows)

    return partialpol_rows


def _generate_timerange(time: np.ndarray, interval: np.ndarray, time_unit: str, interval_unit: str) -> str:
    """Generate a timerange string for the CASA flagging command.

    Args:
        time: The time values.
        interval: The interval values.
        time_unit: The unit of the time values.
        interval_unit: The unit of the interval values.
    Returns:
        A string representing the timerange for the CASA flagging command.
    """
    qa = casa_tools.quanta
    if time_unit != interval_unit:
        interval = np.fromiter(
            map(
                lambda x: qa.convert(
                    qa.quantity(x, interval_unit), time_unit
                )["value"],
                interval
            ),
            dtype=float
        )
    time_min = np.min(time - interval / 2)
    time_max = np.max(time + interval / 2)
    start_time = qa.time(qa.quantity(time_min, time_unit), prec=9, form="ymd")[0]
    end_time = qa.time(qa.quantity(time_max, time_unit), prec=9, form="ymd")[0]

    return f"{start_time}~{end_time}"
