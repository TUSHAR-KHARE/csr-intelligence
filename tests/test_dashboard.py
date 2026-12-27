"""Presentation is a read-only projection; synthetic edge cases keep engine authority."""
from datetime import date
from copy import deepcopy
from io import BytesIO
import json

import pytest

from src.analytics import Filters
from src.analytics.models import json_value
from src.web import create_app, LIMITS
from src.web.processing import load_engine
from src.web.presentation import project_table


def test_table_preserves_source_and_phase1_derived_values(analytics_factory, analytics_rows):
    engine, processed = analytics_factory(analytics_rows)
    before = deepcopy(processed)
    rows = project_table(processed, engine)
    assert list(rows) == list(engine.analyze().record_ids)
    for source in processed.processed_records:
        row = rows[source['record_id']]
        assert row['quantity_mt'] == json_value(source['quantity_for_kpi'])
        assert row['actual_tat'] == json_value(source['derived']['actual_tat'])
        assert row['delivery_delay'] == json_value(source['derived']['delivery_delay'])
        assert row['status'] == source['operational_status']
        assert row['timeliness'] == source['timeliness']
        assert row['ship_to_party_code'] == source['normalized']['ship_to_party']
    assert processed == before


def test_table_identity_and_invalid_quantity_are_not_reclassified(analytics_factory, analytics_rows):
    engine, processed = analytics_factory(analytics_rows)
    rows = list(project_table(processed, engine).values())
    assert rows[0]['distributor'] == rows[1]['distributor']
    assert rows[0]['ship_to_party_code'] != rows[1]['ship_to_party_code']
    assert rows[4]['quantity_mt'] is None and rows[4]['source_quantity'] == '0'
    assert rows[4]['quantity_exclusion_reason'] is not None
    assert rows[4]['actual_tat'] == 3
    assert float(rows[2]['standard_tat']) == 3 and rows[2]['actual_tat'] is None
    assert rows[5]['standard_tat'] is None and rows[5]['actual_tat'] == 4


def test_unidentified_name_and_negative_delay_are_preserved(analytics_factory, analytics_rows):
    analytics_rows[0]['Ship to Party Name'] = '  N/A  '
    engine, processed = analytics_factory(analytics_rows)
    first = next(iter(project_table(processed, engine).values()))
    assert first['distributor'] is None
    assert first['delivery_delay'] == -1
    assert first['timeliness'] == 'On Time'


@pytest.mark.parametrize('filters', [{}, {'status': ['Pending']}, {'city': ['SYNTHETIC no matching city']}])
def test_api_table_uses_exact_engine_cohort(tmp_path, make_csv, analytics_rows, filters):
    path = make_csv(analytics_rows)
    original = path.read_bytes()
    engine = load_engine(path, 'synthetic.csv', date(2026, 1, 31), LIMITS)
    app = create_app({'TESTING': True, 'MAINTENANCE': False, 'TEMP_ROOT': str(tmp_path/'spools')})
    try:
        client = app.test_client()
        boot = client.get('/api/bootstrap').json
        response = client.post('/api/upload', headers={'Origin': 'http://localhost',
            'X-Tab-Key': boot['tab'], 'X-CSRF-Token': boot['csrf']}, data={
            'file': (BytesIO(original), 'synthetic.csv'),
            'parameters': json.dumps({'analysis_date': '2026-01-31', 'filters': filters})})
        assert response.status_code == 200
        actual = response.json['analysis']
        normalized = {key: date.fromisoformat(value) if key.startswith('billing_') else tuple(value)
                      for key, value in filters.items()}
        expected = engine.analyze(Filters(**normalized)).to_dict()
        assert actual['kpis'] == expected['kpis'] and actual['charts'] == expected['charts']
        assert [row['record_id'] for row in actual['table']['rows']] == expected['record_ids']
        assert actual['table']['rows'] == [engine._web_table[key] for key in expected['record_ids']]
        assert path.read_bytes() == original
        assert not list((tmp_path/'spools').iterdir())
    finally:
        app.extensions['csr']['close']()
