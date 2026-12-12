import pipeline.h.cli.utils as utils


# docstring and type hints: inherits from hifa.tasks.restoredata.almarestoredata.ALMARestoreDataInputs.__init__
@utils.cli_wrapper
def hifa_restoredata(vis=None, session=None, products_dir=None, copytoraw=None, rawdata_dir=None, lazy=None,
                     bdfflags=None, ocorr_mode=None, asis=None, exclude_spw=None):
    """Restore calibrated MeasurementSets from archived ASDMs and pipeline data products.

    Restores flagged and calibrated MeasurementSets from archived ASDMs and pipeline flagging and
    calibration data products. This task is called at the beginning of the imaging-only pipeline
    recipe (not in the combined cal+imaging recipe, where :func:`~pipeline.hifa.cli.hifa_importdata` is used instead).

    When importing the ASDM and converting it to a MeasurementSet (MS), if the output MS already
    exists in the output directory the ``importasdm`` conversion step is skipped and the existing
    MS is imported directly.

    ``hifa_restoredata`` assumes the ASDMs are present in the directory given by ``rawdata_dir``
    (default: ``'../rawdata'``). By default (``copytoraw=True``), the flagging and calibration
    data products are copied from ``products_dir`` (default: ``'../products'``) to ``rawdata_dir``
    at the start of the task. If ``copytoraw=False``, the products are expected in ``rawdata_dir``
    alongside the ASDMs.

    The expected products per ASDM are:

    - a compressed tar file of the flag versions at the end of 1-EB calibration, e.g.
      ``uid___A002_X30a93d_X43e.ms.flagversions.tar.gz``
    - a text file with the applycal instructions, e.g.
      ``uid___A002_X30a93d_X43e.ms.calapply.txt``
    - a compressed tar file with the session caltables, e.g.
      ``uid___A001_X74_X29.session_3.caltables.tar.gz``

    The task:

    1. Imports the ASDM(s) to MS.
    2. Removes the default MS.flagversions directory created by the filler.
    3. Restores the final MS.flagversions directory stored by the pipeline.
    4. Restores the final set of 1-EB calibration pipeline flags to the MS.
    5. Restores the final 1-EB calibration tables for each MS.
    6. Applies the calibration tables to each MS.

    Previously executed multi-EB calibration, including self-calibration, is not recovered by
    `hifa_restoredata`.  To recover uv-subtracted visibilities, or apply previously generated
    self-calibration, one must run additional steps as described in the 
    :ref:`casapiperestorescript.py section<sec-piperestore>` of the User's Guide.

    Examples:
        1. Restore the pipeline results for a single ASDM in a single session:

        >>> hifa_restoredata(vis=['uid___A002_X30a93d_X43e'], session=['session_1'], ocorr_mode='ca')

    """
