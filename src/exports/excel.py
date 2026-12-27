from .notes import methodology_notes
"""Editable analytical workbook from the authoritative selected export snapshot."""
from datetime import datetime, timezone, timedelta, date
from decimal import Decimal, localcontext, ROUND_HALF_EVEN
from io import BytesIO
import json
import math

from openpyxl import Workbook
from openpyxl.chart import BarChart, DoughnutChart, AreaChart, Reference
from openpyxl.chart.series import DataPoint
from openpyxl.styles import Font, PatternFill, Alignment

from .context import ExportUnavailable

GREEN = '173E32'
COLORS = {'Delivered': '248664', 'On Time': '248664', 'Pending': 'C5994B',
          'In Transit': '5785B0', 'Delayed': 'CE7367'}
MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
DEFINITIONS = {
    'total_mt': 'Sum of eligible positive finite quantities; every source row retained.',
    'delivered_mt': 'Eligible MT classified Delivered.',
    'pending_mt': 'Eligible MT classified Pending (not dispatched).',
    'in_transit_mt': 'Eligible MT classified In Transit (dispatch evidence, no actual arrival).',
    'outstanding_mt_percentage': '(Pending MT + In Transit MT) / Total MT x 100; unavailable with zero denominator or unresolved status MT. Inclusive limit 10%.',
    'on_time_delivery_records': 'Completed records with reliable delay <= 0.',
    'delayed_delivery_records': 'Completed records with reliable delay > 0; no monthly threshold.',
    'on_time_delivery_rate': 'On-time records / completed records with reliable timeliness x 100.',
    'average_standard_tat': 'Equal-weight mean stored Standard TAT in matched completed cohort.',
    'average_actual_tat': 'Equal-weight mean actual TAT in the same matched completed cohort.',
    'total_unique_vehicles': 'Distinct normalized valid vehicle identifiers.',
    'total_distributors': 'Distinct whitespace/case-normalized Ship to Party Names; codes retained, no fuzzy matching.',
}


def text(cell, value):
    """Explicit string cells prevent formula execution, including uploaded labels."""
    if value is not None and len(str(value)) > 32767:
        raise ExportUnavailable('excel_cell_size', 422)
    cell.value = str(value) if value is not None else None
    if value is not None:
        cell.data_type = 's'


def numeric(cell, value, percent=False):
    if value is None:
        text(cell, 'N/A')
        return
    number = Decimal(str(value))
    converted = float(number)
    # Fail safely rather than emitting corrupt/non-finite or underflowed charts.
    if not math.isfinite(converted) or (number and not converted):
        raise ExportUnavailable('excel_numeric_range', 422)
    cell.value = int(number) if number == number.to_integral_value() and abs(number) < 10**15 else converted
    cell.number_format = ('#,##0' if number == number.to_integral_value() else '#,##0.##') + ('"%"' if percent else '')


def display(value):
    if value is None:
        return 'N/A'
    number = Decimal(str(value))
    with localcontext() as ctx:
        ctx.prec = max(40, len(number.as_tuple().digits) + abs(number.adjusted()) + 5)
        result = format(number.quantize(Decimal('.01'), rounding=ROUND_HALF_EVEN), ',.2f')
    return result.rstrip('0').rstrip('.')


def header(sheet, row, labels):
    for col, label in enumerate(labels, 1):
        cell = sheet.cell(row, col)
        text(cell, label)
        cell.fill = PatternFill('solid', fgColor=GREEN)
        cell.font = Font(name='Calibri', color='FFFFFF', bold=True, size=11)
        cell.alignment = Alignment(vertical='center', wrap_text=True)
    sheet.row_dimensions[row].height = 30


def pair(sheet, label, value):
    row = sheet.max_row + 1
    text(sheet.cell(row, 1), label)
    text(sheet.cell(row, 2), value)


def insights(context):
    """State only engine-verified metrics/flags; no new analytical cohorts."""
    count = context['metadata']['selected_records']
    if not count:
        return ['No records match the applied filters. No operational conclusion is inferred.']
    coverage = context['coverage']
    flag = coverage['quantity']['outstanding_within_limit']
    result = [f'{count} records match the applied filters.',
              'Outstanding MT percentage is unavailable.' if flag is None else
              ('Outstanding MT is within the inclusive 10% limit.' if flag else 'Outstanding MT exceeds the 10% limit.')]
    for key in ('on_time_delivery_rate', 'average_actual_tat'):
        metric = context['kpis'][key]
        result.append(f"{metric['label']}: {display(metric['value'])} {metric['unit']}; "
                      f"cohort: {metric['cohort_records'] if metric['cohort_records'] is not None else 'N/A'}." )
    result.append(f"Excluded quantity records: {coverage['invalid_quantity_records']}; "
                  f"completed records with unresolved timeliness: {coverage['unclassified_delivered_timeliness_records']}.")
    if context['metadata']['provisional']:
        result.append('Results are provisional; consult coverage and source warnings in Report Info.')
    return result


def build_excel_report(context):
    workbook = Workbook()
    workbook.remove(workbook.active)
    summary, charts, records, info = [workbook.create_sheet(n) for n in
        ('Summary', 'Chart Analysis', 'Records', 'Report Info')]
    try:
        metadata = context['metadata']
        india = datetime.fromisoformat(metadata['generated_at']).astimezone(timezone(timedelta(hours=5, minutes=30)))
        period = metadata['reporting_period']
        period_text = f"{period['start'] or 'N/A'} to {period['end'] or 'N/A'} (filtered Billing Dates)"
        header(summary, 1, ['CI Intelligence', 'CSR Intelligence - Analytical Report'])
        pair(summary, 'Reporting period', period_text)
        pair(summary, 'Dataset type', 'Sample Data - synthetic' if metadata['source_mode'] == 'synthetic' else 'Uploaded Data')
        header(summary, 5, ['KPI', 'Value', 'Unit', 'Exact value', 'Approved display', 'Definition', 'Provisional', 'Unavailable reason', 'Cohort records'])
        for row, (key, metric) in enumerate(context['kpis'].items(), 6):
            values = [metric['label'], None, metric['unit'], metric['value'],
                      display(metric['value']), DEFINITIONS[key], str(metric['provisional']),
                      metric['unavailable_reason'], metric['cohort_records']]
            for col, value in enumerate(values, 1):
                text(summary.cell(row, col), value)
            numeric(summary.cell(row, 2), metric['value'], metric['unit'] == '%')
        header(summary, 20, ['Deterministic analytical insights'])
        for item in insights(context):
            summary.append([item])
            summary.merge_cells(start_row=summary.max_row, start_column=1, end_row=summary.max_row, end_column=6)
            summary.row_dimensions[summary.max_row].height = 32

        start = 1
        for key, chart in context['charts'].items():
            stacked = key == 'transporter_performance'
            columns = ['Category', *chart['series'], 'Unclassified', 'Total'] if stacked else ['Category', chart['unit'], 'Exact value']
            header(charts, start, [chart['label']])
            header(charts, start+1, columns)
            data_start = start+2
            for row, item in enumerate(chart['data'], data_start):
                if 'date' in item:
                    charts.cell(row, 1, date.fromisoformat(item['date'])).number_format = 'DD-MM-YYYY'
                else:
                    text(charts.cell(row, 1), item['label'])
                values = [*item['counts'].values(), item['unclassified_records'], item['total_records']] if stacked else [item['value']]
                for col, value in enumerate(values, 2):
                    numeric(charts.cell(row, col), value)
                if not stacked:
                    text(charts.cell(row, 3), item['value'])
            end = data_start + len(chart['data']) - 1
            # Empty charts reference a blank row, never a fabricated zero/category.
            end = max(end, data_start)
            if key in {'delivery_status', 'delivery_performance'}:
                obj = DoughnutChart()
                obj.holeSize = 65
            elif key == 'daily_billing_trend':
                obj = AreaChart()
                obj.y_axis.title = 'MT'
            else:
                obj = BarChart()
                obj.type = 'col' if key == 'tat_comparison' else 'bar'
                obj.grouping = 'stacked' if stacked else 'clustered'
                if stacked:
                    obj.overlap = 100
                # OOXML x_axis is the category axis even on horizontal bars.
                obj.y_axis.title = chart['unit']
                if obj.type == 'bar':
                    obj.y_axis.reverseOrder = True
            if not isinstance(obj, DoughnutChart):
                obj.y_axis.numFmt = '#,##0.##'
                for axis in (obj.x_axis, obj.y_axis):
                    axis.delete = False
                    axis.tickLblPos = 'nextTo'
            obj.title = chart['label'] + (' - source dimension unavailable' if chart.get('available') is False else ' - no eligible data' if not chart['data'] else '')
            obj.title.overlay = False
            if obj.legend is not None:
                obj.legend.overlay = False
            obj.add_data(Reference(charts, min_col=2, max_col=5 if stacked else 2,
                                   min_row=start+1, max_row=end), titles_from_data=True)
            obj.set_categories(Reference(charts, min_col=1, min_row=data_start, max_row=end))
            for index, series in enumerate(obj.series):
                color = COLORS.get(chart['series'][index], '248664') if stacked else '248664'
                series.graphicalProperties.solidFill = color
                series.graphicalProperties.line.solidFill = color
                if isinstance(obj, DoughnutChart) or key == 'tat_comparison':
                    series.data_points = [DataPoint(idx=i, spPr=None) for i in range(len(chart['data']))]
                    for point, item in zip(series.data_points, chart['data']):
                        point.graphicalProperties.solidFill = COLORS.get(item['label'], '5785B0' if point.idx == 0 else '248664')
            if not stacked and not isinstance(obj, DoughnutChart):
                obj.legend = None
            obj.width, obj.height = 24, max(10, len(chart['data'])*.55) if isinstance(obj, BarChart) and obj.type == 'bar' else 10
            charts.add_chart(obj, f'J{start}')
            note = {k:v for k,v in chart.items() if k not in {'data', 'label'}}
            text(charts.cell(end+2, 1), 'Coverage / omissions / availability')
            text(charts.cell(end+2, 2), json.dumps(note, ensure_ascii=False))
            start = max(end+5, start + math.ceil(obj.height/.5)+5)

        columns = context['records']['columns'] + [
            {'key':'record_id','label':'Record ID','format':'text'},
            {'key':'ship_to_party_code','label':'Ship to Party Code','format':'text'}]
        numeric_keys = [c['key'] for c in columns if c['format'] in {'quantity', 'number'}]
        header(records, 1, [c['label'] for c in columns] + [f'{k} (exact)' for k in numeric_keys])
        for row, item in enumerate(context['records']['rows'], 2):
            for col, column in enumerate(columns, 1):
                value = item[column['key']]
                cell = records.cell(row, col)
                if column['key'] in numeric_keys:
                    numeric(cell, value)
                elif column['format'] == 'date' and value:
                    cell.value = datetime.fromisoformat(value)
                    cell.number_format = 'DD-MM-YYYY'
                else:
                    text(cell, value)
            for col, key in enumerate(numeric_keys, len(columns)+1):
                text(records.cell(row, col), item[key])
        records.freeze_panes = 'A2'
        records.auto_filter.ref = records.dimensions
        header(info, 1, ['Report Info', 'Value'])
        for label, value in [
            ('Generated (India time UTC+05:30)', india.isoformat()),
            ('Source', 'Sample Data - synthetic' if metadata['source_mode'] == 'synthetic' else metadata['source_filename']),
            ('Dataset type', metadata['source_mode']), ('Reporting period', period_text),
            ('Records exported', metadata['selected_records']), ('Original validation cutoff', metadata['analysis_date']),
            ('Applied filters', json.dumps(metadata['applied_filters'], ensure_ascii=False)),
            ('Chart limits', json.dumps(metadata['chart_options'])),
            ('Coverage', json.dumps(context['coverage'])), ('Selected warnings', json.dumps(context['warnings'])),
            ('Data & Methodology Notes', json.dumps(methodology_notes(context['source_warnings'], metadata['source_mode'], metadata['source_filename']))),
            ('Methodology', 'Protected Phase 1/2 engine; filters before grouping; chart Top N does not limit Records or KPIs. No table pagination/search restriction.'),
            ('Precision', 'Native Excel numeric cells/charts use Excel floating-point precision. Exact decimal text is retained beside values; Approved display uses half-even, max two decimals. Native Excel number-format rounding can differ at midpoint ties.'),
            ('Limitations', 'Stored Standard TAT policy is not independently verified. Unknowns, excluded quantities and omitted chart groups are disclosed. Source warnings cover the full source.'),
            ('Empty charts', 'Seven editable chart objects remain present; empty support ranges are blank, not zero. Transporter stacks show the four classified categories; unclassified/total counts remain in the support table.'),
            ('Chart fidelity', 'Native 2D doughnut, column, area and horizontal bars preserve populations and units; browser hover, donut center labels and responsive behavior are not Excel features.')]:
            pair(info, label, value)
        for sheet in workbook:
            sheet.sheet_view.showGridLines = False
            if sheet != records:
                sheet.freeze_panes = 'B2'
            for row in sheet:
                for cell in row:
                    if not cell.fill.fgColor.rgb or cell.fill.fgColor.rgb == '00000000':
                        cell.font = Font(name='Calibri', size=11, color=GREEN)
                    cell.alignment = Alignment(vertical='top', wrap_text=True)
            for col in range(1, sheet.max_column+1):
                letter = sheet.cell(1, col).column_letter
                sheet.column_dimensions[letter].width = 24 if col == 1 else 20
            if sheet in (summary, info):
                sheet.column_dimensions['A'].width = 36
                sheet.column_dimensions['B'].width = 62 if sheet == info else 22
                for row in range(2, sheet.max_row+1):
                    sheet.row_dimensions[row].height = 48
            if sheet == summary:
                sheet.column_dimensions['F'].width = 64
        workbook.properties.creator = 'CSR Intelligence'
        workbook.properties.title = 'CSR Analytical Report'
        output = BytesIO()
        workbook.save(output)
        return output.getvalue(), f'CSR_Analysis_Report_{india.date().isoformat()}.xlsx'
    finally:
        workbook.close()
