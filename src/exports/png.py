from .notes import methodology_notes
"""Option B: standalone clean analytical dashboard, never a browser screenshot."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
from pathlib import Path
import unicodedata

from PIL import Image, ImageDraw, ImageFont
from matplotlib import get_data_path
from matplotlib.ft2font import FT2Font

from .context import ExportUnavailable
from .excel import display
from .pdf import chart_image, chart_panels, LOGO, _gate

WIDTH = 3200
MAX_PIXELS = 20_000_000
MAX_TEXT = 120_000
MARGIN, GAP, PAD = 72, 32, 36
INK, MUTED, BACKGROUND, BORDER = '#173E32', '#607A6C', '#F3F7F4', '#DCE7E0'
FONT_DIR = Path(get_data_path())/'fonts/ttf'


def fonts():
    def load(size, bold=False):
        return ImageFont.truetype(str(FONT_DIR/('DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf')),
                                  size, layout_engine=ImageFont.Layout.BASIC)
    return {'title':load(56,True), 'heading':load(36,True), 'body':load(28),
            'small':load(25), 'value':load(56,True), 'label':load(29,True)}


def validate_context(context):
    """Reject representation/resource failures before allocating the dashboard."""
    charmap=FT2Font(str(FONT_DIR/'DejaVuSans.ttf')).get_charmap()
    total=0
    def walk(value):
        nonlocal total
        if isinstance(value,dict):
            for child in value.values(): walk(child)
        elif isinstance(value,(list,tuple)):
            for child in value: walk(child)
        elif isinstance(value,str):
            total+=len(value)
            if total>MAX_TEXT: raise ExportUnavailable('png_image_limits',422)
            if any((ord(c) not in charmap or unicodedata.bidirectional(c) in {'R','AL','AN'} or
                    unicodedata.category(c)=='Cc') and c not in '\n\r\t' for c in value):
                raise ExportUnavailable('png_unsupported_text',422)
    for name in ('metadata','kpis','charts','warnings','source_warnings'): walk(context[name])
    def number(value):
        if value is None:return
        n=Decimal(str(value))
        if not n.is_finite() or n and (abs(n)>Decimal('1e100') or abs(n)<Decimal('1e-100')):
            raise ExportUnavailable('png_plot_range',422)
    for metric in context['kpis'].values():number(metric['value'])
    for chart in context['charts'].values():
        for item in chart['data']:
            if 'counts' in item:
                for value in item['counts'].values():number(value)
                number(item['total_records'])
            else:number(item['value'])


def wrap(text,font,width):
    """Pixel-measured wrapping, including identifiers with no spaces; no ellipsis."""
    lines=[]
    for paragraph in str(text).splitlines() or ['']:
        line=''
        for word in paragraph.split():
            candidate=(line+' '+word).strip()
            if font.getlength(candidate)<=width:
                line=candidate;continue
            if line:lines.append(line);line=''
            while font.getlength(word)>width:
                low,high=1,len(word)
                while low<high:
                    mid=(low+high+1)//2
                    if font.getlength(word[:mid])<=width:low=mid
                    else:high=mid-1
                lines.append(word[:low]);word=word[low:]
            line=word
        lines.append(line)
    return lines


def disclosure(key,chart):
    if chart.get('available') is False:return 'Source dimension unavailable.'
    if key=='delivery_status':
        return f"Unclassified: {display(chart['unclassified_mt'])} MT | Invalid quantities excluded: {chart['invalid_quantity_records']} records"
    if key=='delivery_performance':
        return f"Unclassified completed timeliness: {chart['unclassified_delivered_records']} | Undelivered: {chart['undelivered_records']} records"
    if key=='tat_comparison':
        return f"Matched cohort: {chart['cohort_records']} completed records | Excluded: {chart['excluded_delivered_records']}"
    if key=='daily_billing_trend':return f"Missing Billing Date quantity: {display(chart['missing_billing_date_mt'])} MT | Valid quantities only"
    limit='All' if chart['limit'] is None else f"Top {chart['limit']}"
    if key=='transporter_performance':
        return f"{limit} | Omitted: {chart['omitted_records']} records | Missing transporter: {chart['unidentified_transporter_records']} | Unclassified status / timeliness: {chart['unclassified_status_records']} / {chart['unclassified_timeliness_records']}"
    return f"{limit} | Shown: {display(chart['shown_mt'])} MT | Omitted: {display(chart['omitted_mt'])} MT | Unidentified: {display(chart['unidentified_mt'])} MT"


def dashboard_plan(context):
    """Measure first. The plan contains selected presentation only, never records."""
    validate_context(context)
    face=fonts();meta=context['metadata'];period=meta['reporting_period']
    india=datetime.fromisoformat(meta['generated_at']).astimezone(timezone(timedelta(hours=5,minutes=30)))
    full=WIDTH-2*MARGIN;half=(full-GAP)//2
    header=[('title','CSR Intelligence — Performance Dashboard')]
    header.extend(('body',line) for line in [
        ('Sample Data — synthetic demonstration' if meta['source_mode']=='synthetic' else 'Uploaded Data | '+meta['source_filename']),
        f"Reporting period: {period['start'] or 'N/A'} to {period['end'] or 'N/A'} | Records included: {meta['selected_records']}",
        f"Generated: {india.strftime('%d-%m-%Y %H:%M:%S')} India time (UTC+05:30) | Validation cutoff: {meta['analysis_date']}"])
    selected=[]
    for key,value in meta['applied_filters'].items():
        if value is None:continue
        if isinstance(value,list):
            rendered=', '.join('Unidentified' if v is None else str(v) for v in value) if value else 'None selected'
        else:rendered=str(value)
        selected.append(f"{key.replace('_',' ').title()}: {rendered}")
    header.append(('body','Applied filters: '+(' | '.join(selected) if selected else 'All records; no filters applied')))
    header_lines=[(kind,line) for kind,value in header for line in wrap(value,face[kind],full-210)]
    header_height=sum(face[kind].size+14 for kind,_ in header_lines)+64
    # Four columns by three rows. Grow all cells together if metadata requires it.
    kpi_width=(full-3*GAP)//4
    metrics=[]
    for key,metric in context['kpis'].items():
        label=wrap(metric['label'],face['label'],kpi_width-2*PAD)
        value=wrap(display(metric['value'])+' '+metric['unit'],face['value'],kpi_width-2*PAD)
        note=('Provisional' if metric['provisional'] else 'Eligible records / identifiers')
        if metric['value'] is None:note='N/A — '+str(metric['unavailable_reason']).replace('_',' ')
        notes=wrap(note,face['small'],kpi_width-2*PAD)
        metrics.append({'key':key,'label':label,'value':value,'notes':notes})
    if len(metrics)!=12 or len(context['charts'])!=7:raise ExportUnavailable('png_invalid_context',400)
    kpi_height=max(2*PAD+len(m['label'])*40+len(m['value'])*68+len(m['notes'])*34+14 for m in metrics)
    y=MARGIN+header_height
    kpi_top=y;y+=3*(kpi_height+GAP)+32
    cards=[]
    chart_items=list(context['charts'].items())
    # Three paired rows and the wide transporter chart; engine order preserved.
    for row in [chart_items[0:2],chart_items[2:4],chart_items[4:6],chart_items[6:7]]:
        measured=[]
        for col,(key,chart) in enumerate(row):
            width=full if len(row)==1 else half
            x=MARGIN+col*(half+GAP)
            title=wrap(chart['label']+' ('+chart['unit']+')',face['heading'],width-2*PAD)
            panels=[];height=PAD+len(title)*48+16
            for data in chart_panels(key,chart):
                plot_height=650 if len(row)>1 else 610
                labels=[line for i,item in enumerate(data) if len(item.get('label',''))>28
                        for line in wrap(f"[{i+1}] {item['label']}",face['small'],width-2*PAD)]
                # Counts not drawn as classified transporter stacks stay disclosed.
                unresolved=[line for item in data if item.get('unclassified_records')
                            for line in wrap(f"{item['label']}: {item['unclassified_records']} unclassified / {item['total_records']} total records",face['small'],width-2*PAD)]
                panels.append({'data':data,'height':plot_height,'labels':labels+unresolved})
                height+=plot_height+len(labels+unresolved)*34+12
            notes=wrap(disclosure(key,chart),face['small'],width-2*PAD)
            height+=len(notes)*34+PAD
            measured.append({'key':key,'chart':chart,'x':x,'y':y,'width':width,'height':height,
                             'title':title,'panels':panels,'notes':notes})
        cards.extend(measured);y+=max(card['height'] for card in measured)+GAP
    footer=[
        'Provisional results: verify source exceptions and excluded quantities.' if meta['provisional'] else 'Results reflect the selected analytical view.',
        'Methodology: positive finite quantities only; matched completed-record TAT cohort; normalized distributor names; chart Top N does not limit KPI populations.',
        'Values: half-even rounding, maximum two displayed decimals. Standard TAT policy remains provisionally stored, not independently verified.',
        *['Selected warning: '+v for v in context['warnings']],*['Data & Methodology Notes: '+v for v in methodology_notes(context['source_warnings'], meta['source_mode'], meta['source_filename'])],
        'CSR Intelligence | '+('Synthetic data only — no company records' if meta['source_mode']=='synthetic' else 'Uploaded report — private analytical output')]
    footer_lines=[line for value in footer for line in wrap(value,face['small'],full)]
    height=y+len(footer_lines)*34+MARGIN
    if WIDTH*height>MAX_PIXELS:raise ExportUnavailable('png_image_limits',422)
    return {'size':(WIDTH,height),'fonts':face,'header':header_lines,'header_height':header_height,
            'kpi_top':kpi_top,'kpi_width':kpi_width,'kpi_height':kpi_height,'metrics':metrics,
            'cards':cards,'footer_y':y,'footer':footer_lines,'date':india.date().isoformat()}


def paint_lines(draw,x,y,lines,font,fill=INK,step=None):
    for line in lines:
        draw.text((x,y),line,font=font,fill=fill,anchor='lt')
        y+=step or font.size+12
    return y


def build_png_report(context):
    # Share the PDF render gate: no simultaneous Matplotlib rasterization/font work.
    if not _gate.acquire(blocking=False):raise ExportUnavailable('png_processing_busy',503)
    canvas=None
    try:
        plan=dashboard_plan(context);face=plan['fonts']
        canvas=Image.new('RGB',plan['size'],BACKGROUND);draw=ImageDraw.Draw(canvas)
        with Image.open(LOGO) as original:
            with original.convert('RGB').resize((160,160),Image.Resampling.LANCZOS) as logo:
                canvas.paste(logo,(MARGIN,MARGIN))
        y=MARGIN
        for kind,line in plan['header']:
            y=paint_lines(draw,MARGIN+210,y,[line],face[kind]) + 2
        for i,metric in enumerate(plan['metrics']):
            x=MARGIN+(i%4)*(plan['kpi_width']+GAP);y=plan['kpi_top']+(i//4)*(plan['kpi_height']+GAP)
            draw.rounded_rectangle((x,y,x+plan['kpi_width'],y+plan['kpi_height']),radius=18,fill='white',outline=BORDER,width=2)
            bottom=paint_lines(draw,x+PAD,y+PAD,metric['label'],face['label'],step=40)
            bottom=paint_lines(draw,x+PAD,bottom+14,metric['value'],face['value'],step=68)
            paint_lines(draw,x+PAD,bottom+10,metric['notes'],face['small'],MUTED,34)
        for card in plan['cards']:
            x,y,w=card['x'],card['y'],card['width']
            draw.rounded_rectangle((x,y,x+w,y+card['height']),radius=18,fill='white',outline=BORDER,width=2)
            y=paint_lines(draw,x+PAD,y+PAD,card['title'],face['heading'],step=48)+16
            for panel in card['panels']:
                width=w-2*PAD;height=panel['height']
                try:
                    buffer=chart_image(card['key'],card['chart'],panel['data'],figsize=(width/240,height/240),dpi=240)
                except ExportUnavailable as error:
                    raise ExportUnavailable(error.code.replace('pdf_','png_'),error.status) from error
                try:
                    with Image.open(buffer) as plot:
                        if plot.size!=(width,height):
                            with plot.resize((width,height),Image.Resampling.LANCZOS) as resized:canvas.paste(resized,(x+PAD,y))
                        else:canvas.paste(plot,(x+PAD,y))
                finally:buffer.close()
                y+=height
                y=paint_lines(draw,x+PAD,y,panel['labels'],face['small'],MUTED,34)+12
            paint_lines(draw,x+PAD,y,card['notes'],face['small'],MUTED,34)
        paint_lines(draw,MARGIN,plan['footer_y'],plan['footer'],face['small'],MUTED,34)
        output=BytesIO();canvas.save(output,format='PNG',dpi=(192,192))
        return output.getvalue(),f"CSR_Dashboard_{plan['date']}.png"
    finally:
        if canvas is not None:canvas.close()
        _gate.release()
