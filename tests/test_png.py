"""Synthetic-only Option B PNG correctness, bounds and session protection."""
from copy import deepcopy
from datetime import datetime,timezone
from io import BytesIO
import re

from PIL import Image,ImageDraw
import pytest

from src.exports.context import ExportUnavailable
import src.exports.png as renderer
from src.exports.excel import display,build_excel_report
from src.exports.pdf import build_pdf_report,_gate
from tests.test_excel import app,active
from tests.test_exports import context,selection


@pytest.mark.parametrize('uploaded,filters',[(False,None),(True,{'status':['Pending']}),(False,{'db':['no synthetic match']})])
def test_png_route_selected_metrics_charts_and_metadata(app,uploaded,filters,monkeypatch):
    client,boot,headers,analysis,selected=active(app,filters,uploaded)
    seen={};drawn=[]
    plot=renderer.chart_image;paint=renderer.paint_lines
    def capture(key,chart,data,**options):
        seen.setdefault(key,[]).extend(deepcopy(data))
        return plot(key,chart,data,**options)
    def text(draw,x,y,lines,font,*args,**kwargs):
        drawn.extend(lines)
        return paint(draw,x,y,lines,font,*args,**kwargs)
    monkeypatch.setattr(renderer,'chart_image',capture)
    monkeypatch.setattr(renderer,'paint_lines',text)
    response=client.post('/api/export/png',headers=headers,json=selected)
    assert response.status_code==200,response.json
    assert response.mimetype=='image/png' and response.headers['Cache-Control']=='no-store'
    assert not response.headers.get('ETag')
    assert re.search(r'CSR_Dashboard_\d{4}-\d{2}-\d{2}\.png',response.headers['Content-Disposition'])
    with Image.open(BytesIO(response.data)) as image:
        image.verify()
    with Image.open(BytesIO(response.data)) as image:
        assert image.mode=='RGB' and image.width==3200 and image.width*image.height<=renderer.MAX_PIXELS
        assert image.info['dpi'][0]==pytest.approx(192,abs=.01)
        assert image.getpixel((0,0))==(243,247,244)
        assert set(image.info)=={'dpi'} # No hidden analytical data/capabilities.
    assert seen=={key:chart['data'] for key,chart in analysis['charts'].items()}
    snapshot=app.extensions['csr']['export_context'](boot['tab'],selected)
    plan=renderer.dashboard_plan(snapshot)
    assert len(plan['metrics'])==12 and len(plan['cards'])==7
    for item,metric in zip(plan['metrics'],analysis['kpis'].values(),strict=True):
        assert ' '.join(item['label'])==metric['label']
        assert ' '.join(item['value'])==display(metric['value'])+' '+metric['unit']
        assert all(line in drawn for line in item['label']+item['value'])
    joined=' '.join(drawn)
    assert 'CSR Intelligence — Performance Dashboard' in joined
    assert f"Records included: {len(analysis['record_ids'])}" in joined
    assert analysis['source_metadata']['analysis_date'] in joined
    assert all(value not in joined for value in (boot['tab'],boot['csrf'],selected['source_sha256']))
    if selected['handle']:assert selected['handle'] not in joined
    assert not any(word in joined for word in ('Back to Top','Upload report','Reset Data','Analytical records'))
    from pathlib import Path
    assert not list(Path(app.config['TEMP_ROOT']).iterdir())


def test_png_agrees_with_excel_pdf_and_preserves_context(app):
    client,boot,headers,analysis,selected=active(app)
    snap=app.extensions['csr']['export_context'](boot['tab'],selected,generated_at=datetime(2026,1,31,20,tzinfo=timezone.utc))
    original=deepcopy(snap)
    data,name=renderer.build_png_report(snap)
    assert data.startswith(b'\x89PNG') and name=='CSR_Dashboard_2026-02-01.png' and snap==original
    from pypdf import PdfReader
    pdf,_=build_pdf_report(snap)
    pdf_text=' '.join(p.extract_text() for p in PdfReader(BytesIO(pdf)).pages)
    import openpyxl
    excel,_=build_excel_report(snap)
    workbook=openpyxl.load_workbook(BytesIO(excel))
    for index,(item,metric) in enumerate(zip(renderer.dashboard_plan(snap)['metrics'],snap['kpis'].values(),strict=True),6):
        value=display(metric['value'])
        assert value in ' '.join(item['value']) and value in pdf_text
        assert workbook['Summary'].cell(index,5).value==value
    workbook.close()


def test_png_security_and_cache_failures(app):
    client,boot,headers,analysis,selected=active(app,uploaded=True)
    assert client.post('/api/export/png',json=selected).status_code==403
    assert client.post('/api/export/png',headers={**headers,'Origin':'http://invalid.example'},json=selected).status_code==403
    _,other=context(client)
    response=client.post('/api/export/png',headers=other,json=selected)
    assert response.status_code==409 and response.json['error']=='rebuild_required'
    for value in ({},{'mode':'uploaded'}):assert client.post('/api/export/png',headers=headers,json=value).status_code==400
    for field in ('source_sha256','analysis_date'):
        response=client.post('/api/export/png',headers=headers,json={**selected,field:'wrong'})
        assert response.status_code==409 and response.json['error']=='analysis_changed'
    app.extensions['csr']['cache'].entries.clear()
    assert client.post('/api/export/png',headers=headers,json=selected).status_code==409
    assert client.get('/api/export/png').status_code==405


def test_png_long_filters_labels_and_layout_bounds(app):
    client,boot,headers,analysis,selected=active(app)
    snap=app.extensions['csr']['export_context'](boot['tab'],selected)
    snap['metadata']['applied_filters']['vehicle']=[f'SYNTHETIC-{i:03d}' for i in range(80)]
    snap['charts']['distributor_analysis']['data'][0]['label']='SYNTHETIC '+('Long Distributor Name '*7)+r'$\notACommand$'
    plan=renderer.dashboard_plan(snap)
    assert 'SYNTHETIC-079' in ' '.join(line for kind,line in plan['header'])
    card=next(c for c in plan['cards'] if c['key']=='distributor_analysis')
    assert 'notACommand' in ' '.join(line for p in card['panels'] for line in p['labels'])
    # Measured rectangles must stay inside the canvas and not overlap other cards.
    for i,a in enumerate(plan['cards']):
        assert a['x']>=renderer.MARGIN and a['y']+a['height']<=plan['footer_y']
        assert a['x']+a['width']<=renderer.WIDTH-renderer.MARGIN
        for b in plan['cards'][i+1:]:
            assert a['x']+a['width']<=b['x'] or b['x']+b['width']<=a['x'] or a['y']+a['height']<=b['y'] or b['y']+b['height']<=a['y']
    png,_=renderer.build_png_report(snap)
    with Image.open(BytesIO(png)) as image:assert image.size==plan['size']


@pytest.mark.parametrize('bad',['1e999','1e-999','NaN'])
def test_png_extreme_values_are_safe(app,bad):
    client,boot,headers,analysis,selected=active(app)
    snap=app.extensions['csr']['export_context'](boot['tab'],selected)
    snap['charts']['delivery_status']['data'][0]['value']=bad
    with pytest.raises(ExportUnavailable,match='png_plot_range'):renderer.build_png_report(snap)


def test_png_preallocation_limits_and_gate(app,monkeypatch):
    client,boot,headers,analysis,selected=active(app)
    snap=app.extensions['csr']['export_context'](boot['tab'],selected)
    assert _gate.acquire(blocking=False)
    try:
        with pytest.raises(ExportUnavailable,match='png_processing_busy'):renderer.build_png_report(snap)
    finally:_gate.release()
    snap['metadata']['source_filename']='SYNTHETIC \U0001f6f8.csv'
    with pytest.raises(ExportUnavailable,match='png_unsupported_text'):renderer.build_png_report(snap)
    snap['metadata']['source_filename']='synthetic.csv'
    snap['metadata']['applied_filters']['city']=['SYNTHETIC '*20000]
    with pytest.raises(ExportUnavailable,match='png_image_limits'):renderer.build_png_report(snap)
    snap['metadata']['applied_filters']['city']=None
    def no_canvas(*args,**kwargs):raise AssertionError('Canvas must not be allocated')
    monkeypatch.setattr(renderer,'MAX_PIXELS',1)
    monkeypatch.setattr(renderer.Image,'new',no_canvas)
    with pytest.raises(ExportUnavailable,match='png_image_limits'):renderer.build_png_report(snap)


def test_png_export_does_not_mutate_active_state(app):
    client,boot,headers,analysis,selected=active(app,{'status':['Pending']},True)
    assert client.post('/api/export/png',headers=headers,json=selected).status_code==200
    after=client.post('/api/analyze',headers=headers,json={'handle':selected['handle'],'filters':selected['filters'],'charts':selected['charts']}).json['analysis']
    assert after==analysis
    app.config['RESPONSE_BYTES']=1
    assert client.post('/api/export/png',headers=headers,json=selected).status_code==413


def test_png_unavailable_dimensions_zero_denominator_and_all_categories(app):
    client=app.test_client();boot,headers=context(client)
    sparse=b'Billing Date,DB Delivery Date,LR No.,Qty in MT,Standard TAT\r\n01-01-2026,03-01-2026,SYN-LR,0,2\r\n'
    uploaded=client.post('/api/upload',headers=headers,data={'file':(BytesIO(sparse),'synthetic-sparse.csv')})
    assert uploaded.status_code==200
    payload=uploaded.json;analysis=payload['analysis']
    assert analysis['kpis']['outstanding_mt_percentage']['value'] is None
    assert analysis['kpis']['total_distributors']['value'] is None
    assert analysis['charts']['city_analysis']['available'] is False
    assert client.post('/api/export/png',headers=headers,json=selection(analysis,payload['handle'])).status_code==200
    full=client.post('/api/demo',headers=headers,json={'charts':{'distributor_top':None}}).json['analysis']
    snap=app.extensions['csr']['export_context'](boot['tab'],selection(full))
    card=next(c for c in renderer.dashboard_plan(snap)['cards'] if c['key']=='distributor_analysis')
    assert len(card['panels'])==2
    assert [r for p in card['panels'] for r in p['data']]==full['charts']['distributor_analysis']['data']
    assert renderer.build_png_report(snap)[0].startswith(b'\x89PNG')
