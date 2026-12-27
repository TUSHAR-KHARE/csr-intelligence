"""Synthetic-only management PDF and guarded integration verification."""
from copy import deepcopy
from datetime import datetime, timezone
from io import BytesIO
import re
import pytest
from pypdf import PdfReader
from src.exports.pdf import build_pdf_report, chart_panels, _gate
from src.exports.excel import insights, display, build_excel_report
from src.exports import ExportUnavailable
from tests.test_excel import app, active
from tests.test_exports import context


@pytest.mark.parametrize('uploaded,filters',[(False,None),(True,{'status':['Pending']}),(False,{'db':['no synthetic match']})])
def test_pdf_reconciliation_and_sections(app,uploaded,filters):
    client,boot,headers,analysis,selected=active(app,filters,uploaded)
    response=client.post('/api/export/pdf',headers=headers,json=selected)
    assert response.status_code==200,response.json
    assert response.mimetype=='application/pdf' and response.headers['Cache-Control']=='no-store'
    assert re.search(r'CSR_Performance_Report_\d{4}-\d{2}-\d{2}.pdf',response.headers['Content-Disposition'])
    reader=PdfReader(BytesIO(response.data))
    text='\n'.join(page.extract_text() for page in reader.pages)
    for title in ['CSR Performance Report','Executive summary','Performance overview','Visual analysis','Key insights and limitations','Methodology']:
        assert title in text
    for metric in analysis['kpis'].values():
        assert metric['label'] in text and f"{display(metric['value'])} {metric['unit']}" in text
    for chart in analysis['charts'].values():
        assert chart['label'] in text
        for row in chart['data']:
            if 'value' in row: assert f"{display(row['value'])} {chart['unit']}" in text
    snapshot=app.extensions['csr']['export_context'](boot['tab'],selected)
    for finding in insights(snapshot): assert finding.replace('Report Info','Methodology') in text
    assert analysis['source_metadata']['analysis_date'] in text
    assert f"Records included: {len(analysis['record_ids'])}" in text
    assert 'Source row' not in text and boot['tab'] not in text and boot['csrf'] not in text
    if selected['handle']: assert selected['handle'] not in text
    for number,page in enumerate(reader.pages,1):
        assert f'Page {number}' in page.extract_text() and len(page.extract_text())>50
        assert float(page.mediabox.width)==pytest.approx(595.276,abs=.01)
        assert float(page.mediabox.height)==pytest.approx(841.89,abs=.01)
    assert not reader.trailer['/Root'].get('/OpenAction')
    import openpyxl
    excel,_=build_excel_report(snapshot)
    workbook=openpyxl.load_workbook(BytesIO(excel))
    for i,metric in enumerate(analysis['kpis'].values(),6):
        assert workbook['Summary'].cell(i,5).value==display(metric['value'])
    workbook.close()


def test_pdf_guard_ownership_and_cache(app):
    client,boot,headers,analysis,selected=active(app,uploaded=True)
    assert client.post('/api/export/pdf',json=selected).status_code==403
    assert client.post('/api/export/pdf',headers={**headers,'Origin':'http://invalid.example'},json=selected).status_code==403
    _,other=context(client)
    response=client.post('/api/export/pdf',headers=other,json=selected)
    assert response.status_code==409 and response.json['error']=='rebuild_required'
    assert client.post('/api/export/pdf',headers=headers,json={}).status_code==400
    for key in ['analysis_date','source_sha256']:
        response=client.post('/api/export/pdf',headers=headers,json={**selected,key:'wrong'})
        assert response.status_code==409 and response.json['error']=='analysis_changed'
    app.extensions['csr']['cache'].entries.clear()
    assert client.post('/api/export/pdf',headers=headers,json=selected).status_code==409
    assert client.get('/api/export/pdf').status_code==405


def test_pdf_long_metadata_and_markup(app):
    client,boot,headers,analysis,selected=active(app)
    snapshot=app.extensions['csr']['export_context'](boot['tab'],selected,generated_at=datetime(2026,1,31,20,tzinfo=timezone.utc))
    snapshot['metadata']['source_mode']='uploaded'
    snapshot['metadata']['source_filename']='<img src="https://invalid.example"/>'+'SYNTHETIC-'*100+'.csv'
    snapshot['metadata']['applied_filters']['vehicle']=['SYNTHETIC '+str(i) for i in range(180)]
    snapshot['charts']['city_analysis']['data'][0]['label']=r'SYNTHETIC $\notACommand$'
    before=deepcopy(snapshot)
    data,name=build_pdf_report(snapshot)
    assert name=='CSR_Performance_Report_2026-02-01.pdf' and snapshot==before
    text='\n'.join(p.extract_text() for p in PdfReader(BytesIO(data)).pages)
    assert 'SYNTHETIC 179' in text and '<img src=' in text
    assert _gate.acquire(blocking=False)
    try:
        with pytest.raises(ExportUnavailable,match='pdf_processing_busy'):build_pdf_report(snapshot)
    finally:_gate.release()


def test_pdf_state_and_category_continuations(app):
    client,boot,headers,analysis,selected=active(app,{'status':['Pending']},True)
    response=client.post('/api/export/pdf',headers=headers,json=selected)
    assert response.status_code==200
    after=client.post('/api/analyze',headers=headers,json={'handle':selected['handle'],'filters':selected['filters'],'charts':selected['charts']}).json['analysis']
    assert after==analysis
    chart={'data':[{'label':f'SYNTHETIC {i}'} for i in range(24)]}
    panels=chart_panels('distributor_analysis',chart)
    assert [row for panel in panels for row in panel]==chart['data'] and max(map(len,panels))==10




@pytest.mark.parametrize('value',['1e999','1e-999'])
def test_pdf_unsupported_numeric_magnitudes_fail_safely(app,value):
    client,boot,headers,analysis,selected=active(app)
    snapshot=app.extensions['csr']['export_context'](boot['tab'],selected)
    snapshot['charts']['delivery_status']['data'][0]['value']=value
    with pytest.raises(ExportUnavailable,match='pdf_plot_range'):build_pdf_report(snapshot)


def test_pdf_resource_and_font_guards(app):
    client,boot,headers,analysis,selected=active(app)
    snapshot=app.extensions['csr']['export_context'](boot['tab'],selected)
    snapshot['metadata']['source_filename']='unsupported synthetic \U0001f6f8.csv'
    with pytest.raises(ExportUnavailable,match='pdf_unsupported_text'):build_pdf_report(snapshot)
    snapshot['metadata']['source_filename']='synthetic.csv'
    snapshot['charts']['city_analysis']['data']*=130
    with pytest.raises(ExportUnavailable,match='pdf_report_size'):build_pdf_report(snapshot)
    app.config['RESPONSE_BYTES']=1
    assert client.post('/api/export/pdf',headers=headers,json=selected).status_code==413
