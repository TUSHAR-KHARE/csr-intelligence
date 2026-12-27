"""Welcome-only visits and full-dataset billing constraints around unchanged engines."""
from io import BytesIO
import json

import pytest

from src.web import create_app


@pytest.fixture
def client(tmp_path):
    app=create_app({'TESTING':True,'MAINTENANCE':False,'TEMP_ROOT':str(tmp_path/'spools')})
    with app.test_client() as client:
        yield client
    app.extensions['csr']['close']()


def headers(client):
    context=client.get('/api/bootstrap').json
    return {'Origin':'http://localhost','X-Tab-Key':context['tab'],'X-CSRF-Token':context['csrf']}


def upload(client, payload, filters=None):
    return client.post('/api/upload',headers=headers(client),data={
        'file':(BytesIO(payload),'synthetic.csv'),
        'parameters':json.dumps({'analysis_date':'2026-12-26','filters':filters or {}})})


def test_welcome_neither_loads_nor_serializes_sample(client):
    assert client.application.extensions['csr']['demo'] is None
    page=client.get('/')
    boot=client.get('/api/bootstrap').json
    assert b'Welcome to CSR Intelligence' in page.data
    assert b'12 Performance KPIs' in page.data and b'7 Interactive Charts' in page.data
    assert b'7 Analytical Filters' in page.data
    assert boot['mode']=='welcome' and 'demo' not in boot
    assert 'synthetic-demo.csv' not in page.text
    assert client.application.extensions['csr']['demo'] is None
    demo=client.post('/api/demo',json={},headers=headers(client))
    assert demo.status_code==200 and demo.json['analysis']['mode']=='synthetic'
    assert len(demo.json['analysis']['kpis'])==12 and len(demo.json['analysis']['charts'])==7
    assert client.get('/api/bootstrap').json['mode']=='welcome'


@pytest.mark.parametrize('filters',[
    {'billing_start':'2025-12-31'},{'billing_end':'2026-01-21'},
    {'billing_start':'2026-02-31'},{'billing_start':'20260101'},
    {'billing_start':'bad-date'},{'billing_start':'2026-01-10','billing_end':'2026-01-09'},
    {'billing_end':''},
])
def test_sample_date_rejection_does_not_narrow_protected_engine(client,filters):
    response=client.post('/api/demo',json={'filters':filters},headers=headers(client))
    assert response.status_code==400 and set(response.json)=={'error'}


@pytest.mark.parametrize('filters',[
    {},{'billing_start':'2026-01-01'},{'billing_end':'2026-01-20'},
    {'billing_start':'2026-01-03','billing_end':'2026-01-03'},
    {'status':['Pending']},
])
def test_full_sample_bounds_do_not_shrink_after_filters(client,filters):
    response=client.post('/api/demo',json={'filters':filters},headers=headers(client))
    assert response.status_code==200
    assert response.json['analysis']['billing_date_bounds']=={
        'start':'2026-01-01','end':'2026-01-20','basis':'complete_dataset_valid_billing_dates'}
    if filters.get('billing_start')=='2026-01-03':
        assert response.json['analysis']['reporting_period']['start']=='2026-01-03'
        assert response.json['analysis']['reporting_period']['end']=='2026-01-03'


def test_uploaded_bounds_span_months_and_include_invalid_quantity_dates(client,make_csv,row):
    rows=[{**row,'Billing Date':day,'DB Delivery Date':'','Status':None,'Live Status':None,
           'Qty in MT':quantity} for day,quantity in [('31-01-2026','0'),('01-02-2026','1'),('03-02-2026','2')]]
    response=upload(client,make_csv(rows).read_bytes(),{'billing_start':'2026-02-01'})
    assert response.status_code==200
    data=response.json['analysis']
    assert data['billing_date_bounds']['start']=='2026-01-31' and data['billing_date_bounds']['end']=='2026-02-03'
    assert data['reporting_period']['start']=='2026-02-01'
    assert data['coverage']['selected_records']==2
    rejected=upload(client,make_csv(rows).read_bytes(),{'billing_end':'2026-02-04'})
    assert rejected.status_code==400 and rejected.json['error']=='billing_date_range'


def test_single_day_and_no_valid_billing_dates(client,make_csv,row):
    payload=make_csv([row]).read_bytes()
    good=upload(client,payload,{'billing_start':'2026-01-01','billing_end':'2026-01-01'})
    assert good.status_code==200
    assert good.json['analysis']['billing_date_bounds']['start']==good.json['analysis']['billing_date_bounds']['end']=='2026-01-01'
    invalid=make_csv([{**row,'Billing Date':'invalid'}]).read_bytes()
    no_dates=upload(client,invalid)
    assert no_dates.status_code==200
    assert no_dates.json['analysis']['billing_date_bounds']['start'] is None
    assert upload(client,invalid,{'billing_start':'2026-01-01'}).status_code==400
