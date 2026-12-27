"""Only synthetic datasets are used for workbook, route and privacy verification."""
from datetime import datetime, timezone
from decimal import Decimal
from io import BytesIO
from copy import deepcopy
import json
import re
import zipfile
import xml.etree.ElementTree as ET

import openpyxl
import pytest

from src.web import create_app
from src.exports.excel import build_excel_report, MIME
from src.exports import ExportUnavailable
from src.web.synthetic import demo_csv
from tests.test_exports import context, selection


@pytest.fixture
def app(tmp_path):
    app = create_app({'TESTING':True, 'MAINTENANCE':False, 'TEMP_ROOT':str(tmp_path/'spools')})
    yield app
    app.extensions['csr']['close']()


def active(app, filters=None, uploaded=False):
    client = app.test_client()
    boot, headers = context(client)
    parameters = {'filters': filters or {}, 'charts': {'distributor_top':5, 'city_top':None, 'transporter_top':None}}
    if uploaded:
        parameters['analysis_date'] = '2026-02-01'
        response = client.post('/api/upload', headers=headers, data={
            'file':(BytesIO(demo_csv()), '=synthetic.csv'), 'parameters':json.dumps(parameters)})
    else:
        response = client.post('/api/demo', headers=headers, json=parameters)
    assert response.status_code == 200
    payload = response.json
    return client, boot, headers, payload['analysis'], selection(payload['analysis'], payload.get('handle'))


@pytest.mark.parametrize('uploaded,filters', [(False,None),(True,{'status':['Pending']}),(False,{'db':['no matching synthetic distributor']})])
def test_excel_reconciles_all_selected_metrics_records_and_chart_references(app, uploaded, filters):
    client, boot, headers, analysis, selected = active(app, filters, uploaded)
    response = client.post('/api/export/excel', headers=headers, json=selected)
    assert response.status_code == 200, response.json
    assert response.mimetype == MIME and response.headers['Cache-Control'] == 'no-store'
    assert re.search(r'CSR_Analysis_Report_\d{4}-\d{2}-\d{2}\.xlsx', response.headers['Content-Disposition'])
    workbook = openpyxl.load_workbook(BytesIO(response.data))
    assert workbook.sheetnames == ['Summary','Chart Analysis','Records','Report Info']
    for row, metric in zip(range(6,18), analysis['kpis'].values(), strict=True):
        sheet = workbook['Summary']
        assert sheet.cell(row,1).value == metric['label']
        assert sheet.cell(row,4).value == (str(metric['value']) if metric['value'] is not None else None)
        numeric = sheet.cell(row,2)
        assert numeric.value == ('N/A' if metric['value'] is None else pytest.approx(float(metric['value'])))
        if metric['unit'] == '%':
            assert numeric.number_format.endswith('"%"') if metric['value'] is not None else True
    sheet = workbook['Records']
    assert sheet.max_row == len(analysis['record_ids'])+1
    assert sheet.freeze_panes == 'A2' and sheet.auto_filter.ref == sheet.dimensions
    for row, item in enumerate(analysis['table']['rows'],2):
        assert sheet.cell(row,13).value == item['record_id']
        assert sheet.cell(row,14).value == item['ship_to_party_code']
        for col, column in enumerate(analysis['table']['columns'],1):
            actual, expected = sheet.cell(row,col), item[column['key']]
            if column['format'] in {'number','quantity'}:
                assert actual.value == ('N/A' if expected is None else pytest.approx(float(expected)))
            elif column['format'] == 'date' and expected:
                assert actual.is_date and actual.value.isoformat() == expected
            else:
                assert actual.value == (str(expected) if expected is not None else None)
    chart_sheet = workbook['Chart Analysis']
    assert len(chart_sheet._charts) == 7
    ns = {'c':'http://schemas.openxmlformats.org/drawingml/2006/chart'}
    with zipfile.ZipFile(BytesIO(response.data)) as archive:
        names = archive.namelist()
        assert not any('externalLink' in name or 'vbaProject' in name for name in names)
        for index, (key, data) in enumerate(analysis['charts'].items(),1):
            root = ET.fromstring(archive.read(f'xl/charts/chart{index}.xml'))
            value_axis = root.find('.//c:valAx',ns)
            if value_axis is not None:
                assert value_axis.find('c:numFmt',ns).attrib['formatCode'] == '#,##0.##'
            series = root.findall('.//c:ser',ns)
            assert len(series) == (4 if key=='transporter_performance' else 1)
            for s, item in enumerate(series):
                formula = item.find('.//c:val/c:numRef/c:f',ns).text
                match = re.fullmatch(r"'Chart Analysis'!\$([A-Z]+)\$(\d+)(?::\$[A-Z]+\$(\d+))?",formula)
                assert match, formula
                col, first, last = match.group(1),int(match.group(2)),int(match.group(3) or match.group(2))
                assert last-first+1 == max(1,len(data['data']))
                values = [chart_sheet[f'{col}{r}'].value for r in range(first,last+1)]
                expected = [row['counts'][data['series'][s]] if key=='transporter_performance' else float(row['value']) for row in data['data']]
                assert values == (pytest.approx(expected) if expected else [None])
            refs = [node.text for node in root.findall('.//c:f',ns)]
            assert all('Chart Analysis' in ref and '[' not in ref for ref in refs)
    info = dict(workbook['Report Info'].values)
    assert info['Original validation cutoff'] == analysis['source_metadata']['analysis_date']
    assert json.loads(info['Applied filters']) == analysis['active_filters']
    assert info['Records exported'] == str(len(analysis['record_ids']))
    assert '+05:30' in info['Generated (India time UTC+05:30)']
    assert 'Sample Data' in info['Source'] if not uploaded else info['Source'] == analysis['source_metadata']['source_filename']
    # A report contains no session capabilities or private source hashes/paths.
    strings = [str(c.value) for s in workbook for row in s for c in row if c.value is not None]
    assert not any(boot['tab'] in t or boot['csrf'] in t or selected.get('handle') and selected['handle'] in t for t in strings)
    assert not any(c.data_type == 'f' or c.hyperlink for s in workbook for row in s for c in row)
    assert not list(__import__('pathlib').Path(app.config['TEMP_ROOT']).iterdir())
    workbook.close()


def test_excel_security_failures_and_cache_recovery(app):
    client, boot, headers, analysis, selected = active(app, uploaded=True)
    assert client.post('/api/export/excel',json=selected).status_code == 403
    bad = {**headers,'Origin':'http://elsewhere.invalid'}
    assert client.post('/api/export/excel',headers=bad,json=selected).status_code == 403
    _, other_headers = context(client)
    response = client.post('/api/export/excel',headers=other_headers,json=selected)
    assert response.status_code == 409 and response.json == {'error':'rebuild_required'}
    for value in [None, {}, {'mode':'uploaded'}]:
        assert client.post('/api/export/excel',headers=headers,json=value).status_code in {400,415}
    for key in ['source_sha256','analysis_date']:
        response = client.post('/api/export/excel',headers=headers,json={**selected,key:'wrong'})
        assert response.status_code == 409 and response.json['error']=='analysis_changed'
    app.extensions['csr']['cache'].entries.clear()
    assert client.post('/api/export/excel',headers=headers,json=selected).status_code==409
    assert client.get('/api/export/excel').status_code == 405


def test_precision_injection_empty_and_deterministic_insights(app):
    client, boot, headers, analysis, selected = active(app)
    snapshot = app.extensions['csr']['export_context'](boot['tab'],selected,
        generated_at=datetime(2026,1,31,20,tzinfo=timezone.utc))
    snapshot['kpis']['total_mt']['value'] = '1234567890123456.123456789'
    row = snapshot['records']['rows'][0]
    row['vehicle'] = '=HYPERLINK("https://invalid.example","x")'
    row['ship_to_party_code'] = '00001234'
    row['quantity_mt'] = '1.005'
    snapshot['charts']['city_analysis']['data'][0]['label'] = '+cmd|injected'
    before = deepcopy(snapshot)
    data, name = build_excel_report(snapshot)
    assert snapshot == before and name == 'CSR_Analysis_Report_2026-02-01.xlsx'
    workbook = openpyxl.load_workbook(BytesIO(data))
    assert workbook['Summary']['D6'].value == '1234567890123456.123456789'
    assert workbook['Records']['F2'].value == row['vehicle'] and workbook['Records']['F2'].data_type == 's'
    assert workbook['Records']['N2'].value == '00001234'
    assert workbook['Records']['O2'].value == '1.005'
    assert all(c.data_type != 'f' for s in workbook for cells in s for c in cells)
    workbook.close()
    snapshot['kpis']['total_mt']['value']='1e999'
    with pytest.raises(ExportUnavailable,match='excel_numeric_range'):
        build_excel_report(snapshot)


def test_export_does_not_mutate_active_selection_or_dataset(app):
    client, boot, headers, analysis, selected = active(app, {'status':['Pending']}, True)
    for _ in range(2):
        assert client.post('/api/export/excel',headers=headers,json=selected).status_code==200
    after=client.post('/api/analyze',headers=headers,json={'handle':selected['handle'],'filters':selected['filters'],'charts':selected['charts']}).json['analysis']
    assert after == analysis
    app.config['RESPONSE_BYTES']=1
    assert client.post('/api/export/excel',headers=headers,json=selected).status_code==413
