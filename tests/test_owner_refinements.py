"""Owner corrections: encodings, automatic cutoff, precision and provenance."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from io import BytesIO
import json
from pathlib import Path
import subprocess

import pytest

from src.web import create_app, current_analysis_date
from src.web.csv_encoding import detect_csv_encoding, EncodingChoiceRequired


@pytest.fixture
def web(tmp_path):
    app=create_app({'TESTING':True,'MAINTENANCE':False,'TEMP_ROOT':str(tmp_path/'spools')})
    yield app
    app.extensions['csr']['close']()


def upload(app, payload, name='synthetic.csv', **parameters):
    client=app.test_client()
    boot=client.get('/api/bootstrap').json
    return client.post('/api/upload',headers={'Origin':'http://localhost','X-Tab-Key':boot['tab'],
        'X-CSRF-Token':boot['csrf']},data={'file':(BytesIO(payload),name),'parameters':json.dumps(parameters)})


@pytest.mark.parametrize('encoding',['utf-8','utf-8-sig','cp1252','utf-16','utf-16-le','utf-16-be'])
def test_encoding_autodetection_preserves_names(web, make_csv, row, encoding):
    row['Ship to Party Name']='SYNTHETIC Caf\u00e9 \u2013 North'
    payload=make_csv([row],encoding=encoding).read_bytes()
    response=upload(web,payload)
    assert response.status_code==200
    assert response.json['analysis']['table']['rows'][0]['distributor']=='SYNTHETIC Caf\u00e9 \u2013 North'


@pytest.mark.parametrize('payload',[b'Header\nBad\xc3(',b'Header\nBad\x81',
    b'\xef\xbb\xbfHeader\nBad\xff','Header\nBad\ufffd'.encode(),b'Header\nBad\x01'])
def test_uncertain_or_corrupt_text_requires_explicit_recovery(payload):
    with pytest.raises(EncodingChoiceRequired): detect_csv_encoding(payload)


def test_encoding_recovery_is_sanitized_and_manual_decode_remains_strict(web,make_csv,row):
    row['Ship to Party Name']='SYNTHETIC \u00c2ngelo'
    payload=make_csv([row],encoding='cp1252').read_bytes()
    uncertain=upload(web,payload)
    assert uncertain.status_code==422 and uncertain.json=={'error':'csv_encoding_required'}
    assert 'SYNTHETIC' not in uncertain.text
    explicit=upload(web,payload,encoding='cp1252')
    assert explicit.status_code==200
    assert upload(web,b'Header\nBad\x81',encoding='cp1252').status_code==422


def test_automatic_date_is_current_india_day():
    assert current_analysis_date()==datetime.now(timezone(timedelta(hours=5,minutes=30))).date()


def test_server_cutoff_controls_future_delivery_without_changing_engine(web,make_csv,row,monkeypatch):
    monkeypatch.setattr('src.web.current_analysis_date',lambda:date(2026,1,3))
    payload=make_csv([row]).read_bytes() # DB Delivery Date January 4
    early=upload(web,payload)
    assert early.status_code==200
    data=early.json['analysis']
    assert data['source_metadata']['analysis_date']=='2026-01-03'
    assert data['table']['rows'][0]['status'] is None
    assert data['kpis']['average_actual_tat']['value'] is None
    monkeypatch.setattr('src.web.current_analysis_date',lambda:date(2026,1,5))
    later=upload(web,payload).json['analysis']
    assert later['table']['rows'][0]['status']=='Delivered'
    assert later['kpis']['average_actual_tat']['value']=='3.0'
    # An existing tab's rebuild supplies its original cutoff even after midnight.
    pinned=upload(web,payload,analysis_date='2026-01-03').json['analysis']
    assert pinned==data


def test_xlsx_ignores_csv_encoding_and_preserves_actual_source_rows(web,make_xlsx,row):
    path=make_xlsx([row,{},{**row,'LR No.':'SYN-LR-SECOND'}])
    result=upload(web,path.read_bytes(),'synthetic.xlsx',encoding='not-an-encoding')
    assert result.status_code==200
    assert [r['source_row'] for r in result.json['analysis']['table']['rows']]==[2,4]


def test_csv_source_rows_follow_header_and_keep_record_positions(web,make_csv,row):
    result=upload(web,make_csv([row,{**row,'LR No.':'SYN-LR-SECOND'}]).read_bytes())
    assert result.status_code==200
    assert [r['source_row'] for r in result.json['analysis']['table']['rows']]==[2,3]


def test_decimal_display_matches_independent_python_half_even_oracle():
    values=['1263.775000000000031','1041.3259999999998197','222.45000000000002115',
        '0.14100000000000001','0.43899999999999995','3.000000','1.005','1.015','-1.005','-1.015',
        '-0.00001','999.995','0.005','0.015','9007199254740993.125','1e-7','3E3',None,0,12345]
    script="import {formatNumber} from './src/web/static/format.mjs';console.log(JSON.stringify("+json.dumps(values)+".map(formatNumber)));"
    actual=json.loads(subprocess.check_output(['node','--input-type=module','-e',script],text=True))
    expected=[]
    with localcontext() as context:
        context.prec=80
        for value in values:
            if value is None: expected.append('N/A');continue
            rounded=Decimal(str(value)).quantize(Decimal('.01'),rounding=ROUND_HALF_EVEN)
            if rounded==0: rounded=abs(rounded)
            text=format(rounded,',.2f').rstrip('0').rstrip('.')
            expected.append(text)
    assert actual==expected


def test_template_removes_permanent_date_and_encoding_controls(web):
    page=web.test_client().get('/').text
    assert 'id="analysis-date"' not in page and 'Validate as of' not in page
    assert 'id="encoding-fallback"' in page and 'CSV encoding assistance" hidden' in page
    assert 'This tab only' not in page
    assert 'Tushar Khare' in page and 'SUPPLY CHAIN ANALYTICS' in page
    assert 'https://tushar-khare-portfolio.netlify.app' in page
