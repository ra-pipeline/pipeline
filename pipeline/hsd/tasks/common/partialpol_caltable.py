from __future__ import annotations

import itertools

import numpy as np

import pipeline.infrastructure.casa_tools as casa_tools
import pipeline.infrastructure.logging as logging

__all__ = [
    "get_partialpol_commands_caltable",
]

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
        # filter singlepol spw
        # NB: caltable has two pols even for singlepol spw and
        #     the second pol is fully flagged for singlepol case
        ms_name = tb.getkeyword("MSName")
        num_pol_per_spw = _get_num_pol(ms_name, spws)
        multipol_spws = filter(
            lambda spw: num_pol_per_spw.get(spw, 0) > 1,
            spws
        )

        for a, s, f in itertools.product(antennas, multipol_spws, fields):
            LOG.debug(f"Processing antenna {a} spw {s} field {f}")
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
                partialpol_channels = _get_partialpol_channels(flag)
                if len(partialpol_channels) == 0:
                    # no partially flagged data, skip
                    continue

                # generate the flagging commands for this combination
                time = selected.getcol("TIME")
                interval = selected.getcol("INTERVAL")
                qa = casa_tools.quanta
                for row, chans in partialpol_channels.items():
                    time_quantity = qa.quantity(time[row], time_unit)
                    interval_quantity = qa.quantity(interval[row], interval_unit)
                    timerange = _generate_timerange(time_quantity, interval_quantity)
                    chanrange = _generate_channelrange(chans)
                    if len(chanrange) > 0:
                        cmd = f"field='{f}' spw='{s}:{chanrange}' antenna='{a}' timerange='{timerange}' reason='partialpol_caltable'"
                        cmds.append(cmd)
            finally:
                selected.close()

    return cmds


def _get_num_pol(vis: str, spws: list[int]) -> dict[int, int]:
    """Get number of polarizations per spw.

    Args:
        vis: The MS name.
        spws: List of spw ids.

    Returns:
        Dictionary representing number of polarizations
        per given spw ids.
    """
    num_pol = {}

    with casa_tools.MSMDReader(vis) as msmd:
        for spw in spws:
            ddid = msmd.datadescids(spw)[0]
            polid = msmd.polidfordatadesc(ddid)
            npol = msmd.ncorrforpol(polid)
            num_pol[spw] = npol

    return num_pol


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


def _get_partialpol_channels(flag: np.ndarray) -> dict[int, np.ndarray]:
    """Get the rows that have partially flagged data.

    Args:
        flag: The flag array from the caltable.
    Returns:
        A dictionary of partially flagged channels (value) for each row (key).
    """
    pol_axis = 0
    num_pol = flag.shape[pol_axis]

    # count number of flagged polarizations
    num_flagged = np.count_nonzero(flag, axis=pol_axis)

    # find rows/channels containing partialpol data
    pp_chans, pp_rows = np.where(np.logical_and(
        0 < num_flagged,
        num_flagged < num_pol
    ))
    partialpol_channels = {
        row: pp_chans[pp_rows == row]
        for row in np.unique(pp_rows).tolist()
    }
    if len(partialpol_channels) > 0:
        LOG.info(
            "Found %d rows with partially flagged data",
            len(partialpol_channels)
        )
        LOG.trace("%s", partialpol_channels)

    return partialpol_channels


def _generate_timerange(time: dict, interval: dict) -> str:
    """Generate a timerange string for the CASA flagging command.

    Args:
        time: The time quantity.
        interval: The interval quantity.
    Returns:
        A string representing the timerange for the CASA flagging command.
    """
    qa = casa_tools.quanta
    time_min = qa.sub(time, qa.div(interval, 2))
    time_max = qa.add(time, qa.div(interval, 2))
    start_time = qa.time(time_min, prec=9, form="ymd")[0]
    end_time = qa.time(time_max, prec=9, form="ymd")[0]

    return f"{start_time}~{end_time}"


def _generate_channelrange(chans: np.ndarray) -> str:
    if len(chans) == 0:
        return ""

    sorted_chans = sorted(chans)
    gaps = np.where(np.diff(sorted_chans) > 1)[0]
    if len(gaps) == 0:
        # all continuous
        return f"{sorted_chans[0]}~{sorted_chans[-1]}"
    else:
        chan_str = []
        gap_list = [-1] + gaps.tolist() + [len(sorted_chans) - 1]
        for i, j in zip(gap_list[:-1], gap_list[1:]):
            start_chan = sorted_chans[i + 1]
            end_chan = sorted_chans[j]
            if start_chan == end_chan:
                chan_str.append(f"{start_chan}")
            else:
                chan_str.append(f"{start_chan}~{end_chan}")

        return ";".join(chan_str)
