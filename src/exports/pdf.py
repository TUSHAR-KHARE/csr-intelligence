from .notes import methodology_notes
"""In-memory management PDF. Analytical values come only from the trusted context."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
from pathlib import Path
import math
import os
import threading
import unicodedata
from xml.sax.saxutils import escape

# Font metadata only, never analytical data; keep runtime caches in ignored space.
os.environ.setdefault('MPLCONFIGDIR',str(Path(__file__).resolve().parents[2]/'data/processed/mpl-cache'))
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib import get_data_path
from matplotlib.text import Text
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Patch
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image, Table, TableStyle, KeepTogether

from .context import ExportUnavailable
from .excel import insights, display, DEFINITIONS, COLORS

_gate = threading.BoundedSemaphore(1)
GREEN = colors.HexColor('#173E32')
LOGO = Path(__file__).resolve().parents[1]/'web/static/CSR-Intelligence-logo.png'


def chart_panels(key, chart):
    """Split ranked categories into readable continuations without regrouping/ranking."""
    data = chart['data']
    if key in {'distributor_analysis', 'city_analysis', 'transporter_performance'}:
        return [data[i:i+10] for i in range(0,len(data),10)] or [[]]
    return [data]


def doughnut_legend(figure, ax, chart, data, values):
    """Reserve disjoint plot/legend regions and wrap literal labels to pixel width."""
    figure.set_layout_engine(None)
    ax.set_position([.02, .04, .44, .92])
    legend_ax = figure.add_axes([.51, .04, .47, .92])
    legend_ax.set_axis_off()
    palette = ['#'+COLORS.get(item['label'], '5785B0') for item in data]
    if any(values):
        ax.pie(values, colors=palette, startangle=90, counterclock=False,
               wedgeprops={'width': .32, 'edgecolor': 'white'})
    else:
        ax.set_axis_off()
        ax.text(.5, .5, 'No positive classified values', ha='center', va='center',
                transform=ax.transAxes, fontsize=9, wrap=True)
    renderer = figure.canvas.get_renderer()
    font = FontProperties(size=9)
    # Points for the marker, handle/text gap and a small right margin.
    width = legend_ax.bbox.width - 32*figure.dpi/72
    def wrap_label(value):
        lines = []
        for paragraph in value.splitlines() or ['']:
            line = ''
            for char in paragraph:
                if line and renderer.get_text_width_height_descent(line+char, font, False)[0] > width:
                    lines.append(line.rstrip()); line = ''
                line += char if line else char.lstrip()
            lines.append(line.rstrip())
        return '\n'.join(lines)
    labels = [wrap_label(f"{item['label']}: {display(item['value'])} {chart['unit']}") for item in data]
    legend = legend_ax.legend([Patch(facecolor=color) for color in palette], labels,
                             loc='center left', frameon=False, fontsize=9, borderaxespad=0,
                             handlelength=1.4, handletextpad=.7, labelspacing=1)
    for label in legend.get_texts():
        label.set_parse_math(False)
    bounds = legend.get_window_extent(renderer)
    if bounds.width > legend_ax.bbox.width or bounds.height > legend_ax.bbox.height:
        raise ExportUnavailable('pdf_chart_layout', 422)


def chart_image(key, chart, data, *, figsize=(7.1,3.1), dpi=180):
    figure = Figure(figsize=figsize, dpi=dpi, layout='constrained', facecolor='white')
    FigureCanvasAgg(figure)
    ax = figure.add_subplot()
    try:
        if not data or chart.get('available') is False:
            ax.set_axis_off()
            ax.text(.5,.5,'Source dimension unavailable' if chart.get('available') is False else
                    'No eligible data for this selection',ha='center',va='center',transform=ax.transAxes,color='#173E32')
        elif key in {'delivery_status','delivery_performance'}:
            values = [float(Decimal(str(d['value']))) for d in data]
            if not all(math.isfinite(n) and abs(n)<=1e100 and (not n or abs(n)>=1e-100) for n in values):
                raise ExportUnavailable('pdf_plot_range',422)
            if any(Decimal(str(d['value'])) and not v for d,v in zip(data,values)):
                raise ExportUnavailable('pdf_plot_range',422)
            doughnut_legend(figure, ax, chart, data, values)
        else:
            stacked = key=='transporter_performance'
            values = [d['total_records'] if stacked else d['value'] for d in data]
            numbers = [float(Decimal(str(n))) for n in values]
            if not all(math.isfinite(n) and abs(n)<=1e100 and (not Decimal(str(v)) or abs(n)>=1e-100) for n,v in zip(numbers,values)):
                raise ExportUnavailable('pdf_plot_range',422)
            if key=='daily_billing_trend':
                positions=list(range(len(data)))
                ax.plot(positions,numbers,color='#248664',linewidth=1.8)
                ax.fill_between(positions,numbers,color='#E4F1E9')
                stride=max(1,math.ceil(len(data)/8))
                ticks=sorted(set([*range(0,len(data),stride),len(data)-1]))
                ax.set_xticks(ticks,[data[i]['date'][:10] for i in ticks],rotation=30,ha='right',fontsize=8)
                ax.set_xlabel('Billing Date')
            elif key=='tat_comparison':
                ax.bar(range(len(data)),numbers,color=['#7593AE','#248664'])
                ax.set_xticks(range(len(data)),[d['label'] for d in data],fontsize=9)
            else:
                labels = [f'[{i+1}]' if len(d['label'])>28 else d['label'] for i,d in enumerate(data)]
                if stacked:
                    left=[0]*len(data)
                    for category in chart['series']:
                        counts=[d['counts'][category] for d in data]
                        ax.barh(range(len(data)),counts,left=left,label=category,color='#'+COLORS[category])
                        left=[a+b for a,b in zip(left,counts)] # Geometry only, never an analytical total.
                    ax.legend(loc='upper center',bbox_to_anchor=(.5,1.18),ncol=4,frameon=False,fontsize=8)
                else:
                    ax.barh(range(len(data)),numbers,color='#58967B')
                ax.set_yticks(range(len(data)),labels,fontsize=8)
                ax.invert_yaxis()
                ax.set_xlabel(chart['unit'])
            if key not in {'distributor_analysis','city_analysis','transporter_performance'}:
                ax.set_ylabel(chart['unit'])
                ax.set_ylim(bottom=0)
            else:
                ax.set_xlim(left=0)
            ax.spines[['top','right']].set_visible(False)
            ax.grid(axis='x' if key in {'distributor_analysis','city_analysis','transporter_performance'} else 'y',alpha=.15)
            ax.set_axisbelow(True)
        output=BytesIO()
        # Uploaded labels are literal text, never Matplotlib math expressions.
        for artist in figure.findobj(match=Text):
            artist.set_parse_math(False)
        figure.savefig(output,format='png',dpi=dpi)
        output.seek(0)
        return output
    finally:
        figure.clear()


def build_pdf_report(context):
    if not _gate.acquire(blocking=False):
        raise ExportUnavailable('pdf_processing_busy',503)
    try:
        if 'CSRReport' not in pdfmetrics.getRegisteredFontNames():
            font_dir=Path(get_data_path())/'fonts/ttf'
            pdfmetrics.registerFont(TTFont('CSRReport',str(font_dir/'DejaVuSans.ttf')))
            pdfmetrics.registerFont(TTFont('CSRReportBold',str(font_dir/'DejaVuSans-Bold.ttf')))
        glyphs=pdfmetrics.getFont('CSRReport').face.charToGlyph
        def validate_text(value):
            if isinstance(value,dict):
                for child in value.values(): validate_text(child)
            elif isinstance(value,(list,tuple)):
                for child in value: validate_text(child)
            elif isinstance(value,str):
                if any((ord(c) not in glyphs or unicodedata.bidirectional(c) in {'R','AL','AN'} or
                        unicodedata.category(c)=='Cc') and c not in '\n\t\r' for c in value):
                    raise ExportUnavailable('pdf_unsupported_text',422)
        for key in ('metadata','kpis','charts','warnings','source_warnings'):
            validate_text(context[key])
        if sum(len(chart_panels(k,v)) for k,v in context['charts'].items())>100:
            raise ExportUnavailable('pdf_report_size',422)
        body=ParagraphStyle('CSRBody',fontName='CSRReport',fontSize=9,leading=13,textColor=GREEN,spaceAfter=7,splitLongWords=True)
        heading=ParagraphStyle('CSRHeading',parent=body,fontName='CSRReportBold',fontSize=15,leading=20,spaceBefore=14,spaceAfter=10,keepWithNext=True)
        small=ParagraphStyle('CSRSmall',parent=body,fontSize=8,leading=11)
        def p(value,style=body):
            # ReportLab markup must never interpret uploaded strings as images/links/XML.
            return Paragraph(escape(str(value)).replace('\n','<br/>'),style)
        story=[]
        def section(title): story.append(p(title,heading))
        def lines(items): story.extend(p(item) for item in items)
        metadata=context['metadata']
        india=datetime.fromisoformat(metadata['generated_at']).astimezone(timezone(timedelta(hours=5,minutes=30)))
        period=metadata['reporting_period']
        story.append(Image(str(LOGO),width=70,height=70,hAlign='LEFT'))
        section('CSR Performance Report')
        lines([f"Generated: {india.strftime('%d-%m-%Y %H:%M:%S')} India time (UTC+05:30)",
               'Dataset: Sample Data - synthetic' if metadata['source_mode']=='synthetic' else f"Dataset: Uploaded Data | Source: {metadata['source_filename']}",
               f"Reporting period: {period['start'] or 'N/A'} to {period['end'] or 'N/A'} (filtered Billing Dates)",
               f"Records included: {metadata['selected_records']}"])
        if metadata['source_mode']=='synthetic':
            story.append(p('Sample Data disclosure: independently generated illustrative synthetic records, not company operations.',small))
        section('Applied filters')
        for key,value in metadata['applied_filters'].items():
            if isinstance(value,list):
                rendered=', '.join('Unidentified' if v is None else str(v) for v in value) if value else 'None selected'
            else: rendered=str(value) if value is not None else 'All / open-ended'
            story.append(p(f'{key.replace("_"," ").title()}: {rendered}'))
        section('Executive summary')
        findings=insights(context)
        lines(findings[:2])
        section('Performance overview')
        rows=[[p('Metric',small),p('Value / unit',small),p('Definition / reliability',small)]]
        for key,metric in context['kpis'].items():
            note=DEFINITIONS[key]
            if metric['provisional']: note+=' Provisional.'
            if metric['value'] is None: note+=' Unavailable: '+str(metric['unavailable_reason'])+'.'
            if metric['cohort_records'] is not None: note+=f" Cohort: {metric['cohort_records']} records."
            rows.append([p(metric['label'],small),p(f"{display(metric['value'])} {metric['unit']}",small),p(note,small)])
        table=Table(rows,colWidths=[130,95,286],repeatRows=1,hAlign='LEFT')
        table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#E4F1E9')),
            ('VALIGN',(0,0),(-1,-1),'TOP'),('BOTTOMPADDING',(0,0),(-1,-1),8),
            ('TOPPADDING',(0,0),(-1,-1),7),('LINEBELOW',(0,0),(-1,-1),.3,colors.HexColor('#DEE7E2'))]))
        story.append(table)
        first_chart=True
        for key,chart in context['charts'].items():
            panels=chart_panels(key,chart)
            for index,data in enumerate(panels):
                title=chart['label']+(f' - continuation {index+1}/{len(panels)}' if len(panels)>1 else '')
                # Keep the heading and image together, then permit wrapped labels/notes to paginate.
                block=([p('Visual analysis',heading)] if first_chart else [])+[p(title,heading),Image(chart_image(key,chart,data),width=511,height=223)]
                story.append(KeepTogether(block))
                first_chart=False
                if key in {'distributor_analysis','city_analysis','transporter_performance'}:
                    for i,item in enumerate(data):
                        if len(item['label'])>28:
                            story.append(p(f"[{i+1}] {item['label']}",small))
                # Selectable authoritative value labels; no detailed record table.
                value_labels=[]
                for item in data:
                    label=item.get('label',item.get('date'))
                    if key=='transporter_performance':
                        value='; '.join(f'{name}: {display(item["counts"][name])}' for name in chart['series'])
                        value+=f"; Unclassified: {item['unclassified_records']}; Total: {item['total_records']} records"
                    else: value=f"{display(item['value'])} {chart['unit']}"
                    value_labels.append(f'{label}: {value}')
                if value_labels: story.append(p(' | '.join(value_labels),small))
            notes={k:v for k,v in chart.items() if k not in {'data','series','label','unit'}}
            for name,value in notes.items():
                if name in {'available','unavailable_reason'}: continue
                numeric_keys={'unclassified_mt','missing_billing_date_mt','grouped_mt','shown_mt','omitted_mt','unidentified_mt'}
                rendered=display(value) if name in numeric_keys or isinstance(value,(int,Decimal)) and not isinstance(value,bool) else 'All' if value is None else str(value)
                notes[name]=f"{name.replace('_',' ').title()}: {rendered}"
            story.append(p(' | '.join(v for k,v in notes.items() if k not in {'available','unavailable_reason'}),small))
        section('Key insights and limitations')
        lines([finding.replace('Report Info','Methodology') for finding in findings[2:]] if len(findings)>2 else ['No additional operational conclusion is supported by this selection.'])
        lines(['Verified findings above use the existing analytical values; provisional results require source verification.',
               'Stored Standard TAT policy has not been independently verified. Unknown identities and excluded quantities remain disclosed.'])
        section('Methodology')
        lines([f"Original analytical validation cutoff: {metadata['analysis_date']}",
               'Reporting period uses filtered Billing Dates, independently of the validation cutoff. Filters apply before grouping/ranking; chart Top N does not change KPI populations.',
               'DB Delivery Date is actual arrival. Actual TAT starts at Billing Date. Positive reliable delivery delay is Delayed; nonpositive delay is On Time.',
               'Displayed values use half-even rounding to at most two decimals; underlying context values are unchanged. Charts use floating-point geometry only and zero-based quantitative axes.',
               'Ranked chart categories retain engine order, with readable continuations for All selections. Supporting values and omissions are printed; no detailed records are included.'])
        for scope in ('warnings','source_warnings'):
            for warning in (methodology_notes(context[scope], metadata['source_mode'], metadata['source_filename']) if scope=='source_warnings' else context[scope]):
                label = 'Data & Methodology Notes' if scope=='source_warnings' else 'Warnings'
                story.append(p(f"{label}: {warning}",small))
        output=BytesIO()
        def footer(canvas,doc):
            if doc.page>250:
                raise ExportUnavailable('pdf_report_size',422)
            canvas.saveState();canvas.setFont('CSRReport',8);canvas.setFillColor(GREEN)
            canvas.drawString(42,25,'CSR Intelligence | '+('Sample Data - synthetic' if metadata['source_mode']=='synthetic' else 'Uploaded Data'))
            canvas.drawRightString(A4[0]-42,25,f'Page {doc.page}')
            canvas.restoreState()
        doc=SimpleDocTemplate(output,pagesize=A4,leftMargin=42,rightMargin=42,topMargin=36,bottomMargin=42,
                              title='CSR Performance Report',author='CSR Intelligence')
        doc.build(story,onFirstPage=footer,onLaterPages=footer)
        return output.getvalue(),f'CSR_Performance_Report_{india.date().isoformat()}.pdf'
    finally:
        _gate.release()
