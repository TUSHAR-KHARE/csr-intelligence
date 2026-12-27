"""Practical local Windows audit checks; independently synthetic data only."""
import csv
from io import BytesIO, StringIO
import json

import openpyxl
import pytest

from src.web import create_app
from src.web.synthetic import demo_csv
from tests.test_web import context, upload
from tests.test_exports import selection


@pytest.fixture
def app(tmp_path):
    result = create_app({'TESTING': True, 'MAINTENANCE': False, 'TEMP_ROOT': str(tmp_path/'spool')})
    yield result
    result.extensions['csr']['close']()


def test_independent_csv_xlsx_reports_and_replacement_cannot_cross_owners(app):
    client = app.test_client()
    _, a = context(client); _, b = context(client)
    first = upload(client, a, demo_csv()).json
    sample = client.get('/downloads/sample.xlsx')
    second = upload(client, b, sample.data, 'synthetic.xlsx').json
    assert first['analysis']['kpis'] == second['analysis']['kpis']
    assert first['handle'] != second['handle']
    for headers, foreign in ((a, second), (b, first)):
        assert client.post('/api/analyze', headers=headers, json={'handle': foreign['handle']}).status_code == 409
        assert client.post('/api/clear', headers=headers, json={'handle': foreign['handle']}).status_code == 204
        for fmt in ('pdf', 'excel', 'png'):
            response = client.post('/api/export/'+fmt, headers=headers,
                                   json=selection(foreign['analysis'], foreign['handle']))
            assert response.status_code == 409 and response.json == {'error': 'rebuild_required'}
    replacement = upload(client, a, demo_csv()).json
    assert replacement['handle'] != first['handle']
    own = client.post('/api/analyze', headers=b, json={'handle': second['handle']})
    assert own.status_code == 200 and own.json['analysis'] == second['analysis']
    assert app.extensions['csr']['intake'].used == 0
    assert not list(app.extensions['csr']['processor'].root.iterdir())


def test_rejected_request_responses_remain_private_and_noncacheable(app):
    client = app.test_client(); _, headers = context(client)
    responses = [client.post('/api/demo', json={}),
                 client.post('/api/demo', headers=headers, json={'kpis': {'total_mt': '999'}}),
                 client.post('/api/analyze', headers=headers, json={'handle': 'unknown'})]
    app.extensions['csr']['upload_bytes'] = 16
    responses.append(upload(client, headers, b'x'*17))
    assert [r.status_code for r in responses] == [403, 400, 409, 413]
    for response in responses:
        assert response.headers['Cache-Control'] == 'no-store'
        assert response.headers['X-Content-Type-Options'] == 'nosniff'
        assert response.headers['Referrer-Policy'] == 'no-referrer'
        assert "frame-ancestors 'none'" in response.headers['Content-Security-Policy']
        assert not response.headers.get('Set-Cookie')
        assert 'Traceback' not in response.text and 'spool' not in response.text
    assert app.extensions['csr']['intake'].used == 0


def test_uploaded_markup_and_formula_labels_stay_literal_in_excel(app):
    rows = list(csv.DictReader(StringIO(demo_csv().decode())))
    markup = '<img src=x onerror=alert(1)> SYNTHETIC'
    formula = '=HYPERLINK("https://invalid.example","SYNTHETIC")'
    rows[0]['Ship to Party Name'] = markup
    rows[0]['Vehicle No'] = formula
    stream = StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader(); writer.writerows(rows)
    client = app.test_client(); _, headers = context(client)
    response = upload(client, headers, stream.getvalue().encode())
    assert response.status_code == 200
    data = response.json
    assert data['analysis']['table']['rows'][0]['distributor'] == markup
    result = client.post('/api/export/excel', headers=headers,
                         json=selection(data['analysis'], data['handle']))
    assert result.status_code == 200
    book = openpyxl.load_workbook(BytesIO(result.data))
    try:
        cells = [cell for sheet in book for row in sheet for cell in row]
        assert any(cell.value == markup for cell in cells)
        assert any(cell.value == formula and cell.data_type == 's' for cell in cells)
        assert not any(cell.data_type == 'f' or cell.hyperlink for cell in cells)
    finally:
        book.close()
