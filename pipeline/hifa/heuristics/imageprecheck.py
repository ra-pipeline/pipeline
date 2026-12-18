import os
import re
import shutil
import uuid

import numpy as np
from casatasks.private.imagerhelpers.imager_base import PySynthesisImager
from casatasks.private.imagerhelpers.imager_parallel_continuum import PyParallelContSynthesisImager
from casatasks.private.imagerhelpers.input_parameters import ImagerParameters

import pipeline.infrastructure as infrastructure
import pipeline.infrastructure.mpihelpers as mpihelpers
import pipeline.infrastructure.utils as utils
from pipeline.infrastructure import casa_tools

LOG = infrastructure.get_logger(__name__)


class ImagePreCheckHeuristics:
    def __init__(self, inputs):
        self.inputs = inputs
        self.context = inputs.context
        self._channel_flags = {}

    # Below maxBR is the maxAllowedBeamAxialRatio that will be in the SBSummary table as of cycle 7
    # Note that axial ratio comparisons have been disabled for Cycle 7 (see PIPE-208).
    # We still calculate and post ratios in the weblog.
    def compare_beams(self, beam_0p0, beam_0p5, beam_1p0, beam_2p0, minAR, maxAR, maxBR):

        cqa = casa_tools.quanta

        beams = {0.0: beam_0p0, 0.5: beam_0p5, 1.0: beam_1p0, 2.0: beam_2p0}

        # Define predicted beam areas and beam ratios.
        if beam_0p0 is not None:
            beamArea_0p0 = cqa.mul(beam_0p0['minor'], beam_0p0['major'])
            # Ratios should be rounded to 2 digits (PIPE-208)
            beamRatio_0p0 = cqa.tos(cqa.div(beam_0p0['major'], beam_0p0['minor']), 2)
        else:
            beamArea_0p0 = None
            beamRatio_0p0 = None

        if beam_0p5 is not None:
            beamArea_0p5 = cqa.mul(beam_0p5['minor'], beam_0p5['major'])
            beamRatio_0p5 = cqa.tos(cqa.div(beam_0p5['major'], beam_0p5['minor']), 2)
        else:
            beamArea_0p5 = None
            beamRatio_0p5 = None

        if beam_1p0 is not None:
            beamArea_1p0 = cqa.mul(beam_1p0['minor'], beam_1p0['major'])
            beamRatio_1p0 = cqa.tos(cqa.div(beam_1p0['major'], beam_1p0['minor']), 2)
        else:
            beamArea_1p0 = None
            beamRatio_1p0 = None

        if beam_2p0 is not None:
            beamArea_2p0 = cqa.mul(beam_2p0['minor'], beam_2p0['major'])
            beamRatio_2p0 = cqa.tos(cqa.div(beam_2p0['major'], beam_2p0['minor']), 2)
        else:
            beamArea_2p0 = None
            beamRatio_2p0 = None

        # Define PI requested beam area range
        minARbeamArea = cqa.mul(minAR, minAR)
        maxARbeamArea = cqa.mul(maxAR, maxAR)

        # Define a default value of maxBR if none is available (i.e. Cycle 5, 6 data)
        if cqa.getvalue(maxBR) == 0.0:
            maxBR = cqa.quantity(2.5)

        # PI requested resolution range is not available, robust=0.5 (pre-Cycle 5 data and all 7m-array datasets)
        if (cqa.getvalue(minAR) == 0.0) and \
           (cqa.getvalue(maxAR) == 0.0):
            hm_robust = 0.5
            hm_robust_score_value = 1.0
            hm_robust_score_longmsg = 'No beam goal information found'
            hm_robust_score_shortmsg = 'No beam goal'

        # robust=0.5 beam area in range
        elif cqa.le(minARbeamArea, beamArea_0p5) and \
             cqa.le(beamArea_0p5, maxARbeamArea):
            hm_robust = 0.5
            hm_robust_score_value = 1.0
            hm_robust_score_longmsg = 'Predicted robust=0.5 beam is within the PI requested range'
            hm_robust_score_shortmsg = 'Beam within range'

        # robust=0.0 beam area in range
        elif beamArea_0p0 is not None and \
             cqa.le(minARbeamArea, beamArea_0p0) and \
             cqa.le(beamArea_0p0, maxARbeamArea):
            hm_robust = 0.0
            hm_robust_score_value = 0.85
            hm_robust_score_longmsg = 'Predicted non-default robust=0.0 beam is within the PI requested range'
            hm_robust_score_shortmsg = 'Beam within range using non-default robust'

        # robust=1.0 beam area in range
        elif beamArea_1p0 is not None and \
             cqa.le(minARbeamArea, beamArea_1p0) and \
             cqa.le(beamArea_1p0, maxARbeamArea):
            hm_robust = 1.0
            hm_robust_score_value = 0.85
            hm_robust_score_longmsg = 'Predicted non-default robust=1.0 beam is within the PI requested range'
            hm_robust_score_shortmsg = 'Beam within range using non-default robust'

        # robust=2.0 beam area in range
        elif beamArea_2p0 is not None and \
             cqa.le(minARbeamArea, beamArea_2p0) and \
             cqa.le(beamArea_2p0, maxARbeamArea):
            hm_robust = 2.0
            hm_robust_score_value = 0.85
            hm_robust_score_longmsg = 'Predicted non-default robust=2.0 beam is within the PI requested range'
            hm_robust_score_shortmsg = 'Beam within range using non-default robust'

        # robust=2.0 beam area out of range
        elif beamArea_2p0 is not None and \
             cqa.lt(beamArea_2p0, minARbeamArea):
            hm_robust = 2.0
            hm_robust_score_value = 0.25
            hm_robust_score_longmsg = 'The beam is too small, the predicted non-default robust=2.0 beam cannot achieve PI beam area'
            hm_robust_score_shortmsg = 'Beam is too small'
        # robust=0.0 beam area out of range
        elif beamArea_0p0 is not None and \
             cqa.gt(beamArea_0p0, maxARbeamArea):
            hm_robust = 0.0
            hm_robust_score_value = 0.25
            hm_robust_score_longmsg = 'The beam is too large, the predicted non-default robust=0.0 beam cannot achieve PI beam area'
            hm_robust_score_shortmsg = 'Beam is too large'
        else:
            hm_robust = 0.5
            hm_robust_score_value = 0.25
            hm_robust_score_longmsg = 'Requested beam area range falls in robust gap'
            hm_robust_score_shortmsg = 'Requested beam falls in robust gap'

        return hm_robust, (hm_robust_score_value, hm_robust_score_longmsg, hm_robust_score_shortmsg), beamRatio_0p0, beamRatio_0p5, beamRatio_1p0, beamRatio_2p0

    def get_cached_channel_flags(self, msname, field, spw):
        """Channel flags of one field and spw selection in one MS, cached for the stage."""
        key = (msname, field, spw)
        if key not in self._channel_flags:
            # from ImageParamsHeuristics.get_channel_flags, set in pipeline/hifa/tasks/imageprecheck/imageprecheck.py
            flags = self.get_channel_flags(msname, field, spw)
            if flags.size == 0:  # failed read, do not cache
                return flags
            self._channel_flags[key] = flags
        return self._channel_flags[key]

    def synthesized_beams(self, image_heuristics, field, spwspec, robusts, pixperbeam=5.0, parallel='automatic'):
        """Synthesized beam per robust value from a single Briggs weight density pass (no makePSF)."""
        cqa = casa_tools.quanta
        spwids = re.compile(r"[ ,]+(\d+)").findall(' %s' % spwspec)
        spwids = set(map(int, spwids))

        largest_primary_beam_size = image_heuristics.largest_primary_beam_size(spwspec, 'TARGET')

        vislist, scanlist, spwlist, antlist = [], [], [], []
        casa_tools.imager.done()
        try:
            for vis in image_heuristics.vislist:
                ms = image_heuristics.observing_run.get_ms(name=vis)

                antenna_ids = image_heuristics.antenna_ids('TARGET', [os.path.basename(vis)])
                antenna_ids = antenna_ids[os.path.basename(vis)]

                scans = [scan for scan in ms.scans
                         if 'TARGET' in scan.intents
                         and any(part.strip() in {f.name for f in scan.fields} for part in field.split(','))]

                scanids = ','.join(utils.deduplicate(str(scan.id) for scan in scans))

                taql = '&&'.join('||'.join(f'ANTENNA{n}=={i}' for i in antenna_ids) for n in (1, 2))

                real_spwids = []
                for spwid in spwids:
                    real_spwid = image_heuristics.observing_run.virtual2real_spw_id(spwid, ms)
                    # continue if the spw was not used for these scans
                    if not [scan for scan in scans if real_spwid in {spw.id for spw in scan.spws}]:
                        continue

                    try:
                        if casa_tools.imager.selectvis(vis=vis, field=field, spw=real_spwid, scan=scanids, taql=taql,
                                                       usescratch=False, writeaccess=False):
                            real_spwids.append(real_spwid)
                    except Exception as e:
                        LOG.warning('Could not select spw %s of %s.\n%s', real_spwid, vis, e)

                if real_spwids:
                    vislist.append(vis)
                    scanlist.append(scanids)
                    spwlist.append(','.join(map(str, real_spwids)))
                    antlist.append(f"{','.join(map(str, antenna_ids))}&")

            if not vislist:
                LOG.warning('No data for field %s' % (field))
                return dict.fromkeys(robusts, 'invalid')

            aipsfieldofview = '%4.1farcsec' % (2.0 * np.asarray(largest_primary_beam_size).item())
            advice = casa_tools.imager.advise(takeadvice=False, amplitudeloss=0.5, fieldofview=aipsfieldofview)
        finally:
            casa_tools.imager.done()

        if not advice[0]:
            LOG.warning('imager.advise failed for TARGET Field %s SPW %s - no valid data?', field, spwspec)
            return dict.fromkeys(robusts, 'invalid')

        cell = '%.2garcsec' % (cqa.convert(advice[2], 'arcsec')['value'] / (0.5 * pixperbeam))

        field_list = [f.strip() for f in field.split(',')]
        field_ids = image_heuristics.field('TARGET', field_list, vislist=vislist)

        gridder = image_heuristics.gridder('TARGET', field_list, spwspec=spwspec)

        imsize = image_heuristics.imsize(fields=field_ids, cell=[cell], primary_beam=largest_primary_beam_size,
                                         centreonly=True, vislist=vislist)

        if gridder == 'mosaic':
            imsize_mosaic = image_heuristics.imsize(fields=field_ids, cell=[cell],
                                                    primary_beam=largest_primary_beam_size, vislist=vislist)
            if any(npix_mosaic > 2.0 * npix_sf for npix_mosaic, npix_sf in zip(imsize_mosaic, imsize)):
                imsize = [casa_tools.synthesisutils.getOptimumSize(int(2.0 * npix_sf)) for npix_sf in imsize]
            else:
                imsize = imsize_mosaic

        if image_heuristics.is_eph_obj(field.split(',')[0]):
            phasecenter = 'TRACKFIELD'
        else:
            _, phasecenter = image_heuristics.phasecenter(field_ids, vislist=vislist, shift_to_nearest_field=True,
                                                          primary_beam=largest_primary_beam_size, intent='TARGET')

        mosweight = image_heuristics.mosweight('TARGET', field)

        do_parallel = mpihelpers.parse_mpi_input_parameter(parallel)
        # Fallback to serial mode if parallel was requested but MPI is not available
        if do_parallel and not mpihelpers.is_mpi_ready():
            LOG.warning(
                'Parallel synthesis imaging was requested (parallel=%s) but no CASA MPI session is active. '
                'Falling back to serial imager (PySynthesisImager).',
                parallel,
            )
            do_parallel = False

        imagename = str(uuid.uuid4())

        params = ImagerParameters(
            msname=vislist,
            scan=scanlist,
            antenna=antlist,
            spw=spwlist,
            field=field,
            phasecenter=phasecenter,
            imagename=imagename,
            imsize=imsize,
            cell=cell,
            gridder=gridder,
            mosweight=mosweight,
            weighting='briggs',
            specmode='mfs',
            conjbeams=False,
            psterm=False,
            mterm=False,
            dopbcorr=False,
            parallel=do_parallel
        )

        if do_parallel:
            imager = PyParallelContSynthesisImager(params=params)
        else:
            imager = PySynthesisImager(params=params)
        beams = {}
        template = None
        try:
            try:
                imager.initializeImagers()
                imager.initializeNormalizers()
                imager.setWeighting()
                # The parallel imager leaves the combined density on disk
                if not do_parallel:
                    density_image = imager.SItool.getweightdensity()
                elif mosweight:
                    density_image = f'{imagename}.gridwt_moswt'
                else:
                    density_image = f'{imagename}.gridwt_temp'
            finally:
                imager.deleteTools()

            with casa_tools.ImageReader(density_image) as image:
                density = image.getchunk()
                trc = [density.shape[0] - 1, density.shape[1] - 1] + [0] * (density.ndim - 2)
                template = image.subimage(region=casa_tools.regionmanager.box(blc=[0] * density.ndim, trc=trc),
                                          dropdeg=True, keepaxes=[0, 1, 2, 3])
            density = density.reshape(density.shape[0], density.shape[1], -1)
            density = density[..., density.any(axis=(0, 1))]

            for robust in robusts:
                weights = np.zeros(density.shape[:2])
                for plane in np.moveaxis(density, -1, 0):
                    f2 = (5.0 * 10.0 ** -robust) ** 2 / (np.sum(plane**2) / np.sum(plane))
                    weights += plane / (1.0 + plane * f2)

                # The weights are symmetric about half a cell off the grid centre (truncation in CASA
                # VisImagingWeight), so remove the resulting phase ramp before taking the real part
                nx, ny = weights.shape
                kx = np.arange(nx) - nx // 2
                ky = np.arange(ny) - ny // 2
                psf = np.fft.fftshift(np.fft.fft2(np.fft.ifftshift(weights)))
                psf = (psf * np.exp(-1j * np.pi * (kx[:, None] / nx + ky[None, :] / ny))).real

                if weights.sum() <= 0:
                    beams[robust] = 'invalid'
                    continue

                psf_name = f'{imagename}.r{robust}'

                template.subimage(outfile=f'{psf_name}.psf').done()
                with casa_tools.ImageReader(f'{psf_name}.psf') as image:
                    image.putchunk((psf / weights.sum())[:, :, np.newaxis, np.newaxis])

                casa_tools.synthesisutils.fitPsfBeam(imagename=psf_name)
                with casa_tools.ImageReader(f'{psf_name}.psf') as image:
                    beam = image.restoringbeam()

                if cqa.convert(beam['minor'], 'arcsec')['value'] <= 1e-5:
                    beams[robust] = 'invalid'
                    continue

                # CAS-11193: round to 3 digits
                beams[robust] = {
                    axis: {'value': float('%.3g' % cqa.convert(beam[axis], 'arcsec')['value']), 'unit': 'arcsec'}
                    for axis in ('major', 'minor')}
                beams[robust]['positionangle'] = beam['positionangle']
        finally:
            if template is not None:
                template.done()
            for name in utils.glob_ordered(f'{imagename}.*'):
                shutil.rmtree(name)

        return beams
