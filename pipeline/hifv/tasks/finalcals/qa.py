import collections.abc

import pipeline.infrastructure.logging as logging
import pipeline.infrastructure.pipelineqa as pqa
import pipeline.infrastructure.utils as utils
import pipeline.qa.scorecalculator as qacalc
from . import Finalcals
from . import FinalcalsResults


LOG = logging.get_logger(__name__)


class FinalcalsQAHandler(pqa.QAPlugin):
    result_cls = FinalcalsResults
    child_cls = None
    generating_task = Finalcals

    def handle(self, context, result):
        # get a QA score for fraction of failed (flagged) bandpass solutions in the bandpass table
        # < 5%   of data flagged  --> 1
        # 5%-60% of data flagged  --> 1 to 0
        # > 60%  of data flagged  --> 0

        vis = result.inputs['vis']
        m = context.observing_run.get_ms(vis)

        if result.flaggedSolnApplycalbandpass and result.flaggedSolnApplycaldelay:
            self._checkKandBsolution(result.flaggedSolnApplycaldelay, m)
            self._checkKandBsolution(result.flaggedSolnApplycalbandpass, m)

            score1 = qacalc.score_total_data_flagged_vla_bandpass(
                result.bpdgain_touse, result.flaggedSolnApplycalbandpass['antmedian']['fraction']
            )
            score2 = qacalc.score_total_data_vla_delay(result.ktypecaltable, result.inputs['vis'])
            scores = [score1, score2]

            # PIPE-2585: median delay > 100 ns for a whole polarization, per baseband.
            try:
                scores.extend(qacalc.score_finalcals_median_delay(m, result.ktypecaltable))
            except Exception as ex:
                LOG.warning('Unable to compute the finalcals median delay QA score for %s: %s', m.basename, ex)
                LOG.debug('Traceback for finalcals median delay QA score', exc_info=True)

            # PIPE-2585: <= 30 s of unflagged BP calibrator data on the majority of antennas, per band.
            try:
                shortsol1 = context.evla['msinfo'][m.name].shortsol1
                scores.extend(
                    qacalc.score_finalcals_bpcal_unflagged_time(m, result.flaggedSolnApplycalbandpass, shortsol1)
                )
            except Exception as ex:
                LOG.warning('Unable to compute the finalcals BP calibrator unflagged time QA score for %s: %s',
                            m.basename, ex)
                LOG.debug('Traceback for finalcals BP calibrator unflagged time QA score', exc_info=True)

            # PIPE-2585: antennas with high bandpass phase RMS relative to the others, per baseband and polarization.
            try:
                scores.extend(qacalc.score_finalcals_bp_phase_rms_outliers(m, result.bpcaltable))
            except Exception as ex:
                LOG.warning('Unable to compute the finalcals bandpass phase RMS outlier QA score for %s: %s',
                            m.basename, ex)
                LOG.debug('Traceback for finalcals bandpass phase RMS outlier QA score', exc_info=True)

            # PIPE-2585: short - long solint phase variance > 60 deg^2 on > 2 antennas (decoherence), per band.
            try:
                longsolint = context.evla['msinfo'][m.name].longsolint
                scores.extend(
                    qacalc.score_finalcals_phase_decoherence(
                        m, result.phaseshortgaincaltable, result.finalphasegaincaltable, longsolint
                    )
                )
            except Exception as ex:
                LOG.warning('Unable to compute the finalcals phase decoherence QA score for %s: %s', m.basename, ex)
                LOG.debug('Traceback for finalcals phase decoherence QA score', exc_info=True)

            # PIPE-2585: phase jumps > 50 deg between consecutive complex gain calibrator visits, per spw.
            try:
                scores.extend(qacalc.score_finalcals_phase_jumps(m, result.finalphasegaincaltable))
            except Exception as ex:
                LOG.warning('Unable to compute the finalcals phase jump QA score for %s: %s', m.basename, ex)
                LOG.debug('Traceback for finalcals phase jump QA score', exc_info=True)

            # PIPE-2585: gains > 1.5 or < 0.5 for a whole polarization and/or >= 2/3 of spws in a baseband,
            # per baseband and polarization.
            try:
                scores.extend(qacalc.score_finalcals_gain_amplitude_range(m, result.finalampgaincaltable))
            except Exception as ex:
                LOG.warning('Unable to compute the finalcals gain amplitude QA score for %s: %s', m.basename, ex)
                LOG.debug('Traceback for finalcals gain amplitude QA score', exc_info=True)
        else:
            LOG.error('Error with bandpass and/or delay table.')
            scores = [
                pqa.QAScore(
                    0.0,
                    longmsg='No flagging stats about the bandpass table or info in delay table.',
                    shortmsg='Bandpass or delay table problem.',
                )
            ]

        # PIPE-2512: add QA score for spw solint
        for bandname, spw_solint in result.spw_solint.items():
            score3 = qacalc.score_spw_solint(vis, bandname, spw_solint)
            if score3:
                scores.append(score3)

        result.qa.pool.extend(scores)

    @staticmethod
    def _checkKandBsolution(table, m):

        antenna_names = [a.name for a in m.antennas]

        for antenna in table['antspw']:
            spwcollect = []
            for spw in table['antspw'][antenna]:
                for pol in table['antspw'][antenna][spw]:
                    frac = table['antspw'][antenna][spw][pol]['fraction']
                    if frac == 1.0:
                        spwcollect.append(str(spw))
            if len(spwcollect) > 1:
                spwcollect = sorted(set(spwcollect))
                spwcollect = [int(spw) for spw in spwcollect]
                spwcollect.sort()
                spwcollect = [str(spw) for spw in spwcollect]
                # PIPE-2585: per-spw flagging messages are logged at INFO so they no longer appear as weblog warnings.
                LOG.info(
                    'Antenna {!s}, spws: {!s} have a flagging fraction of 1.0.'.format(
                        antenna_names[antenna], ','.join(spwcollect)
                    )
                )

        return


class FinalcalsListQAHandler(pqa.QAPlugin):
    """
    QA handler for a list containing FinalcalsResults.
    """

    result_cls = collections.abc.Iterable
    child_cls = FinalcalsResults

    def handle(self, context, result):
        # collate the QAScores from each child result, pulling them into our
        # own QAscore list
        collated = utils.flatten([r.qa.pool for r in result])
        result.qa.pool.extend(collated)
