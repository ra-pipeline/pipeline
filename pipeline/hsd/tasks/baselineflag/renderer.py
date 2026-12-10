"""Render single-dish baseline-flagging summaries and statistics plots."""
from __future__ import annotations

import os
import collections
from typing import TYPE_CHECKING

import pipeline.infrastructure.renderer.basetemplates as basetemplates
import pipeline.infrastructure.filenamer as filenamer
import pipeline.infrastructure.logging as logging
import pipeline.infrastructure.renderer.logger as logger
import pipeline.infrastructure.utils as utils
from pipeline.hsd.tasks.common import qautils
from pipeline.hsd.tasks.common import utils as sdutils

if TYPE_CHECKING:
    from pipeline.infrastructure import Context
    from pipeline.hsd.tasks.baselineflag import SDBLFlagResults
    from pipeline.infrastructure.renderer.logger import Plot

LOG = logging.get_logger(__name__)


class T2_4MDetailsBLFlagRenderer(basetemplates.T2_4MDetailsDefaultRenderer):
    """Render the baseline-flagging task's WebLog pages."""

    def __init__( self, uri:str = 'hsd_blflag.mako',
                  description:str = 'Flag data by Tsys and statistics of spectra',
                  always_rerender:bool = False):
        """Initialize the baseline-flagging WebLog renderer.

        Args:
            uri: Mako template used for the main WebLog page.
            description: Human-readable description of the task.
            always_rerender: Whether to regenerate the page on every render.
        """
        super().__init__(
            uri=uri, description=description, always_rerender=always_rerender)

    @qautils.aggregate_qascores
    @qautils.sort_qascores
    def render(self, context: Context, result: SDBLFlagResults) -> str:
        """Render the task page after aggregating and sorting QA scores.

        Args:
            context: Pipeline context.
            result: Results from single-dish baseline flagging.

        Returns:
            Rendered HTML document.
        """
        # This method modifies the result object,
        # but the changes do not propagate to the original result or context,
        # since they are local in render() thanks to the mechanism of PL infrastructure.
        # Therefore there is no need to bracket the aggregation process
        # with stashing and recovering the original result.qa.pool here.

        return super().render(context, result)

    def update_mako_context(self, ctx: dict, context: Context, results: SDBLFlagResults):
        """Add summary tables and statistics subpages to the template context.

        Args:
            ctx: Mako template context to update.
            context: Pipeline context.
            results: Baseline-flagging task results.
        """
        # per field, spw table
        accum_flag_field = accumulate_flag_per_source_spw(context, results)
        table_rows_field = make_summary_table_per_field(accum_flag_field)
        dovirtual = sdutils.require_virtual_spw_id_handling(context.observing_run)
        ctx.update({'per_field_summary_table_rows': table_rows_field,
                    'dovirtual': dovirtual})

        # accumulate plots for statistics page
        plots_list = []
        for r in results:
            plots_list.extend( r.outcome['plots'] )

        # per_type plots with histogram selector
        type_list = list( set([ p.get('type') for p in plots_list ]) )
        subpages_per_type = {}
        for type in type_list:
            sub_plots_list = [ p for p in plots_list if p.get('type') == type ]
            filename = 'hsd_blflag_statistics_' + type.replace( ' ', '_' ) + '.html'
            title = "Flag Statistics: {}".format(type)
            html = self._prepare_subpage( 'hsd_blflag_statistics_per_type.mako', context, results, sub_plots_list,
                                          filename, title,
                                          allflags=False, myflag=True, types=False )
            subpages_per_type[type] = html

        # per EB table
        accum_flag_eb = accumulate_flag_per_eb( context, results )
        table_rows_eb = make_summary_table_per_eb( accum_flag_eb )
        ctx.update( { 'per_eb_summary_table_rows': table_rows_eb,
                      'subpages_per_type'        : subpages_per_type,
                      'dovirtual'                : dovirtual } )

    def _prepare_subpage(self, uri: str, context: Context, results: SDBLFlagResults,
                         plots_list: list[Plot], filename: str, title: str,
                         allflags: bool | None = False,
                         myflag: bool | None = False,
                         types: bool | None = True) -> str:
        """Render a statistics subpage and return its output filename.

        Args:
            uri: Mako template used for the subpage.
            context: Pipeline context.
            results: Baseline-flagging task results.
            plots_list: Plot records to include.
            filename: Output filename.
            title: Page title.
            allflags: Whether to include every flag category in plot filters.
            myflag: Whether to include the selected category's flag fraction.
            types: Whether to include plot-type filter data.

        Returns:
            Basename of the rendered HTML file.
        """
        wrappers = []
        for plot in plots_list:
            wrapper = logger.Plot( plot['FigFileDir'] + plot['plot'],
                                   x_axis="Xaxis",
                                   y_axis="Yaxis",
                                   field=plot['field'],
                                   parameters = {
                                       'vis'                  : plot['vis'],
                                       'type'                 : plot['type'],
                                       'spw'                  : plot['spw'],
                                       'ant'                  : plot['ant'],
                                       'field'                : plot['field'],
                                       'pol'                  : plot['pol'],
                                       'outlier_Tsys'         : plot['outlier_Tsys'],
                                       'rms_prefit'           : plot['rms_prefit'],
                                       'rms_postfit'          : plot['rms_postfit'],
                                       'runmean_prefit'       : plot['runmean_prefit'],
                                       'runmean_postfit'      : plot['runmean_postfit'],
                                       'expected_rms_prefit'  : plot['expected_rms_prefit'],
                                       'expected_rms_postfit' : plot['expected_rms_postfit'],
                                       'myflag'               : plot['myflag']
                                   } )
            wrappers.append( wrapper )

        renderer = SDBLFlagStatisticsPlotRenderer( uri, context, results, wrappers,
                                                   filename, title,
                                                   allflags=allflags, myflag=myflag, types=types )
        with renderer.get_file() as fileobj:
            fileobj.write(renderer.render())

        return os.path.basename(renderer.path)


class SDBLFlagStatisticsPlotRenderer( basetemplates.JsonPlotRenderer ):
    """Render JSON metadata for flag-statistics plot subpages."""
    def __init__(self, uri: str, context: Context, results: SDBLFlagResults, plots: list[Plot],
                 filename: str, title: str,
                 allflags: bool | None = False, myflag: bool | None = False, types: bool | None = True):
        """Initialize the JSON renderer for a statistics subpage.

        Args:
            uri: Mako template used for the subpage.
            context: Pipeline context.
            results: Baseline-flagging task results.
            plots: Plot objects to describe in the output.
            filename: Output filename.
            title: Subpage title.
            allflags: Whether to include every flag category in plot filters.
            myflag: Whether to include the selected category's flag fraction.
            types: Whether to include plot-type filter data.
        """
        self.allflags = allflags
        self.myflag   = myflag
        self.types    = types

        outfile = filenamer.sanitize( filename.replace( " ", "_") )
        super(SDBLFlagStatisticsPlotRenderer, self ).__init__( uri, context, results, plots, title, outfile )

    def update_json_dict(self, d: dict, plot: Plot) -> None:
        """Add configured flag-category filters to one plot's JSON data.

        Args:
            d: JSON metadata dictionary to update.
            plot: Plot whose flag fractions and type are added.
        """
        if self.myflag:
            d['myflag']               = plot.parameters['myflag']['frac']
        if self.types:
            d['type']                 = plot.parameters['type']
        if self.allflags:
            d['outlier_Tsys']         = plot.parameters['outlier_Tsys']['frac']
            d['rms_prefit']           = plot.parameters['rms_prefit']['frac']
            d['rms_postfit']          = plot.parameters['rms_postfit']['frac']
            d['runmean_prefit']       = plot.parameters['runmean_prefit']['frac']
            d['runmean_postfit']      = plot.parameters['runmean_postfit']['frac']
            d['expected_rms_prefit']  = plot.parameters['expected_rms_prefit']['frac']
            d['expected_rms_postfit'] = plot.parameters['expected_rms_postfit']['frac']


def accumulate_flag_per_eb(context: Context, results: SDBLFlagResults) -> dict:
    """Aggregate per-category and CASA flag counts for each execution block.

    Args:
        context: Pipeline context.
        results: Baseline-flagging results to aggregate.

    Returns:
        A mapping from measurement-set names to accumulated flag counts.

    Raises:
        RuntimeError: If a target field is missing from a CASA flag summary.
    """
    accum_flag = collections.OrderedDict()
    for r in results:
        vis = r.inputs['vis']
        ms = context.observing_run.get_ms(vis)
        accum_flag.setdefault(ms.name, {})

        summaries = r.outcome['summary']
        nrow_tot = 0

        # acquire the keys and set the dictionary
        accum_flag.setdefault(ms.name, {})
        for key in summaries[0]['nflags'].keys():
            accum_flag[ms.name][key] = 0

        # sum up the flag countes
        for summary in summaries:
            nflags = summary['nflags']
            nrow = summary['nrow']
            nrow_tot = nrow_tot + nrow
            for key in nflags.keys():
                accum_flag[ms.name][key] = accum_flag[ms.name][key] + nflags[key]
        accum_flag[ms.name]['total'] = nrow_tot

        # pack flagdata outputs
        accum_flag[ms.name]['flagdata_before'] = 0
        accum_flag[ms.name]['flagdata_after']  = 0
        accum_flag[ms.name]['flagdata_total']  = 0
        before, after = r.outcome['flagdata_summary']
        for fieldobj in ms.get_fields(intent='TARGET'):
            field_candidates = filter(lambda x: x in after,
                                      set([fieldobj.name, fieldobj.name.strip('"'), fieldobj.clean_name]))
            try:
                field = next(field_candidates)
            except StopIteration:
                raise RuntimeError('No flag summary for field "{}"'.format(fieldobj.name))
            accum_flag[ms.name]['flagdata_before'] += before[field]['flagged']
            accum_flag[ms.name]['flagdata_after']  += after[field]['flagged']
            accum_flag[ms.name]['flagdata_total']  += after[field]['total']

    return accum_flag


def make_summary_table_per_eb(accum_flag: dict) -> list[str]:
    """Format the per-execution-block flag totals for a WebLog table.

    Args:
        accum_flag: Mapping of measurement-set names to accumulated counts.

    Returns:
        HTML table cell data for the per-execution-block summary.
    """
    FlagSummaryEB_TR = collections.namedtuple(
        'FlagSummaryEB',
        'ms baseline_rms_post baseline_rms_pre running_mean_post running_mean_pre expected_rms_post expected_rms_pre outlier_tsys frac_before frac_additional frac_total' )

    rows = []
    for ms_name in accum_flag.keys():
        row_total = accum_flag[ms_name]['total']
        frac_before = accum_flag[ms_name]['flagdata_before']*100.0/accum_flag[ms_name]['flagdata_total']
        frac_after  = accum_flag[ms_name]['flagdata_after']*100.0/accum_flag[ms_name]['flagdata_total']
        tr = FlagSummaryEB_TR( ms_name,
                               '{:.3f} %'.format(accum_flag[ms_name]['RmsPostFitFlag']*100.0/row_total),
                               '{:.3f} %'.format(accum_flag[ms_name]['RmsPreFitFlag']*100.0/row_total),
                               '{:.3f} %'.format(accum_flag[ms_name]['RunMeanPostFitFlag']*100.0/row_total),
                               '{:.3f} %'.format(accum_flag[ms_name]['RunMeanPreFitFlag']*100.0/row_total),
                               '{:.3f} %'.format(accum_flag[ms_name]['RmsExpectedPostFitFlag']*100.0/row_total),
                               '{:.3f} %'.format(accum_flag[ms_name]['RmsExpectedPreFitFlag']*100.0/row_total),
                               '{:.3f} %'.format(accum_flag[ms_name]['TsysFlag']*100.0/row_total),
                               '{:.3f} %'.format( frac_before ),
                               '{:.3f} %'.format( frac_after - frac_before ),
                               '{:.3f} %'.format( frac_after ) )
        rows.append(tr)

    return utils.merge_td_columns(rows, num_to_merge=0)


def accumulate_flag_per_source_spw(context: Context, results: SDBLFlagResults) -> dict:
    """Aggregate before-and-after flag totals by field and spectral window.

    accum_flag[field][spw] = {'additional': # of flagged in task,
                              'total': # of total samples,
                              'before': # of flagged before task,
                              'after': total # of flagged}
    Args:
        context: Pipeline context.
        results: Baseline-flagging results to aggregate.

    Returns:
        A nested mapping from field and virtual spectral-window IDs to total,
        before, after, and additional flag counts.

    Raises:
        RuntimeError: If a target field is missing from a CASA flag summary.
    """
    accum_flag = {}
    for r in results:
        vis = r.inputs['vis']
        ms = context.observing_run.get_ms(vis)
        before, after = r.outcome['flagdata_summary']
        assert before['name'] == 'before' and after['name'] == 'after', "Got unexpected flag summary"
        for fieldobj in ms.get_fields(intent='TARGET'):
            field_candidates = filter(lambda x: x in after,
                                      set([fieldobj.name, fieldobj.name.strip('"'), fieldobj.clean_name]))
            try:
                field = next(field_candidates)
            except StopIteration:
                raise RuntimeError('No flag summary for field "{}"'.format(fieldobj.name))
            accum_flag.setdefault(field, {})
            fieldflag = after[field]
            spwflag = fieldflag['spw']
            for spw, flagval in spwflag.items():
                vspw = context.observing_run.real2virtual_spw_id(spw, ms)
                accum_flag[field].setdefault(vspw, dict(before=0, additional=0, after=0, total=0))
                # sum up incremental flags
                accum_flag[field][vspw]['before'] += before[field]['spw'][spw]['flagged']
                accum_flag[field][vspw]['after'] += flagval['flagged']
                accum_flag[field][vspw]['total'] += flagval['total']
                accum_flag[field][vspw]['additional'] += (flagval['flagged'] - before[field]['spw'][spw]['flagged'])
    return accum_flag


def make_summary_table_per_field(flagdict):
    """Format per-field and per-spectral-window flag fractions for WebLog.

    Args:
        flagdict: Nested mapping of field and spectral-window flag counts.

    Returns:
        HTML table cell data for the per-field summary.
    """
    # will hold all the flag summary table rows for the results
    FlagSummaryField_TR = collections.namedtuple('FlagSummaryField', 'field spw before additional total')
    rows = []
    for field, flagperspw in flagdict.items():
        for spw, flagval in flagperspw.items():
            frac_before = flagval['before'] / flagval['total']
            frac_total = flagval['after'] / flagval['total']
            frac_additional = (flagval['after'] - flagval['before']) / flagval['total']
            tr = FlagSummaryField_TR(field, spw,
                                     '%0.3f%%' % (frac_before*100),
                                     '%0.3f%%' % (frac_additional*100),
                                     '%0.3f%%' % (frac_total*100))
            rows.append(tr)

    return utils.merge_td_columns(rows, num_to_merge=2)
