from copy import deepcopy
from datetime import date
from decimal import Decimal, localcontext
import json

import pytest

from src import process_file
from src.analytics import AnalyticsEngine, Filters
from src.analytics.models import KPI_LABELS, distributor_identity

D = Decimal


def test_exact_twelve_kpis_and_eligible_quantity_reconciliation(analytics_factory, analytics_rows):
    engine, _ = analytics_factory(analytics_rows)
    result = engine.analyze()
    assert tuple(result.kpis) == tuple(KPI_LABELS)
    assert len(result.kpis) == 12
    assert result.kpis['total_mt'].value == 47
    assert result.kpis['delivered_mt'].value == 37
    assert result.kpis['pending_mt'].value == 5
    assert result.kpis['in_transit_mt'].value == 5
    assert result.coverage['quantity']['classified_mt'] == result.kpis['total_mt'].value
    assert result.coverage['quantity']['outstanding_mt'] == 10
    assert result.coverage['invalid_quantity_records'] == 1
    assert result.kpis['total_mt'].provisional
    assert abs(result.kpis['outstanding_mt_percentage'].value - D(10) / D(47) * 100) < D('1e-25')
    assert result.coverage['quantity']['outstanding_within_limit'] is False


@pytest.mark.parametrize('pending,within', [('1', True), ('0.9', True), ('1.1', False),
                                          ('1.00000000000000000000000000001', False)])
def test_outstanding_inclusive_ten_percent_threshold(analytics_factory, analytics_rows, pending, within):
    delivered = {**analytics_rows[0], 'Qty in MT': '9'}
    awaiting = {**analytics_rows[3], 'Qty in MT': pending}
    result = analytics_factory([delivered, awaiting])[0].analyze()
    assert result.coverage['quantity']['outstanding_within_limit'] is within
    if pending == '1':
        assert result.kpis['outstanding_mt_percentage'].value == 10
        assert result.kpis['outstanding_mt_percentage'].display == '10.00'


@pytest.mark.parametrize('qty', ['0', '-1', '', 'not numeric', 'NaN', 'Infinity'])
def test_zero_denominator_and_invalid_quantities(analytics_factory, analytics_rows, qty):
    engine, source = analytics_factory([{**analytics_rows[0], 'Qty in MT': qty}])
    result = engine.analyze()
    assert len(result.record_ids) == 1
    assert result.kpis['total_mt'].value == 0
    assert result.kpis['outstanding_mt_percentage'].value is None
    assert result.coverage['quantity']['outstanding_within_limit'] is None
    assert result.kpis['on_time_delivery_records'].value == 1  # MT does not gate delivery record counts.
    assert result.kpis['average_actual_tat'].value == 2
    assert source.processed_records[0]['quantity_valid'] is False
    assert result.validation_exceptions


def test_unresolved_status_quantity_disclosed_and_ratio_unavailable(analytics_factory, analytics_rows):
    unknown = {**analytics_rows[2], 'Status': 'Delivered', 'Qty in MT': '2'}
    engine, _ = analytics_factory([analytics_rows[0], unknown])
    result = engine.analyze()
    assert result.kpis['total_mt'].value == 12
    assert result.kpis['delivered_mt'].value == 10
    assert result.coverage['quantity']['unclassified_mt'] == 2
    assert result.coverage['quantity']['classified_mt'] + result.coverage['quantity']['unclassified_mt'] == 12
    assert result.kpis['outstanding_mt_percentage'].value is None
    assert result.kpis['outstanding_mt_percentage'].unavailable_reason == 'unresolved_operational_status_quantity'
    assert result.coverage['unclassified_operational_records'] == 1
    assert result.charts['delivery_status']['unclassified_mt'] == 2


def test_unresolved_invalid_quantity_is_excluded_not_imputed(analytics_factory, analytics_rows):
    unknown = {**analytics_rows[2], 'Status': 'Delivered', 'Qty in MT': '0'}
    result = analytics_factory([analytics_rows[0], unknown])[0].analyze()
    assert result.kpis['outstanding_mt_percentage'].value == 0
    assert result.kpis['outstanding_mt_percentage'].provisional
    assert result.coverage['unclassified_operational_records'] == 1


def test_record_based_timeliness_and_matching_tat_cohorts(analytics_factory, analytics_rows):
    result = analytics_factory(analytics_rows)[0].analyze()
    assert result.kpis['on_time_delivery_records'].value == 2
    assert result.kpis['delayed_delivery_records'].value == 1
    assert abs(result.kpis['on_time_delivery_rate'].value - D(200) / 3) < D('1e-25')
    assert result.coverage['delivered_records'] == 4
    assert result.coverage['valid_timeliness_records'] == 3
    assert result.coverage['unclassified_delivered_timeliness_records'] == 1
    assert result.kpis['average_standard_tat'].cohort_records == result.kpis['average_actual_tat'].cohort_records == 3
    assert result.kpis['average_standard_tat'].value == 3
    assert result.kpis['average_actual_tat'].value == 3
    assert result.kpis['average_standard_tat'].display == result.kpis['average_actual_tat'].display == '3.00'


def test_no_completed_cohort_returns_na_not_zero(analytics_factory, analytics_rows):
    result = analytics_factory(analytics_rows[2:4])[0].analyze()
    assert result.kpis['on_time_delivery_records'].value == 0
    assert result.kpis['delayed_delivery_records'].value == 0
    for key in ('on_time_delivery_rate', 'average_standard_tat', 'average_actual_tat'):
        assert result.kpis[key].value is None
        assert result.kpis[key].display == 'N/A'
    assert result.charts['delivery_performance']['data'] == []
    assert result.charts['tat_comparison']['data'] == []


def test_zero_standard_tat_is_valid_and_averages_unweighted(analytics_factory, analytics_rows):
    first = {**analytics_rows[0], 'Standard TAT': '0', 'Qty in MT': '1000'}
    second = {**analytics_rows[1], 'Standard TAT': '2', 'Qty in MT': '1'}
    result = analytics_factory([first, second])[0].analyze()
    assert result.kpis['average_standard_tat'].value == 1
    assert result.kpis['average_actual_tat'].value == 3


def test_negative_delay_is_on_time_never_early_category(analytics_factory, analytics_rows):
    result = analytics_factory([analytics_rows[0]])[0].analyze()
    assert result.kpis['on_time_delivery_records'].value == 1
    assert result.kpis['delayed_delivery_records'].value == 0
    assert [x['label'] for x in result.charts['delivery_performance']['data']] == ['On Time', 'Delayed']


def test_unique_vehicles_and_distributors_owner_identity_rule(analytics_factory, analytics_rows):
    engine, original = analytics_factory(analytics_rows)
    before = deepcopy(original)
    result = engine.analyze()
    assert result.kpis['total_unique_vehicles'].value == 4
    assert result.kpis['total_distributors'].value == 4
    alpha = next(g for g in result.distributor_traceability if g['identity'] == 'alpha db')
    assert alpha['ship_to_party_codes'] == ['001', '002']
    chart = next(g for g in result.charts['distributor_analysis']['data'] if g['key'] == 'alpha db')
    assert chart['value'] == 30 and chart['ship_to_party_codes'] == ['001', '002']
    assert len(alpha['record_ids']) == 2
    assert original == before
    assert original.processed_records[0]['normalized']['ship_to_party'] == '001'


def test_different_spellings_are_not_fuzzy_merged(analytics_factory, analytics_rows):
    rows = [analytics_rows[0], {**analytics_rows[1], 'Ship to Party Name': 'Alpha-DB'}]
    result = analytics_factory(rows)[0].analyze()
    assert result.kpis['total_distributors'].value == 2
    assert {g['identity'] for g in result.distributor_traceability} == {'alpha db', 'alpha-db'}


@pytest.mark.parametrize('name', [None, '', '  ', 'N/A', '-', 'bad\x01name'])
def test_unidentified_names_not_replaced_by_code(analytics_factory, analytics_rows, name):
    result = analytics_factory([{**analytics_rows[0], 'Ship to Party Name': name}])[0].analyze()
    assert result.kpis['total_distributors'].value == 0
    assert result.kpis['total_distributors'].provisional
    assert result.coverage['unidentified_distributor_records'] == 1
    assert result.coverage['unidentified_distributor_mt'] == 10
    assert result.charts['distributor_analysis']['data'] == []
    assert result.charts['distributor_analysis']['unidentified_mt'] == 10
    assert result.distributor_traceability == ()


def test_native_invalid_name_is_not_a_distributor(make_xlsx, analytics_rows):
    result = process_file(make_xlsx([{**analytics_rows[0], 'Ship to Party Name': True}]),
                          analysis_date=date(2026, 1, 31))
    analytics = AnalyticsEngine(result).analyze()
    assert analytics.kpis['total_distributors'].value == 0


def test_whitespace_capitalization_identity_only():
    assert distributor_identity('  SYN\t DB\nName ') == 'syn db name'
    assert distributor_identity('SYN DB Name') == distributor_identity('syn db name')
    assert distributor_identity('SYN-DB Name') != distributor_identity('SYN DB Name')


def test_missing_vehicle_is_disclosed(analytics_factory, analytics_rows):
    result = analytics_factory([{**analytics_rows[0], 'Vehicle No': None}])[0].analyze()
    assert result.kpis['total_unique_vehicles'].value == 0
    assert result.coverage['unidentified_vehicle_records'] == 1


def test_exact_decimal_sum_and_presentation_rounding(analytics_factory, analytics_rows):
    rows = [{**analytics_rows[0], 'Qty in MT': '1.00000000000000000000000000001'},
            {**analytics_rows[1], 'Qty in MT': '0.00000000000000000000000000002'}]
    result = analytics_factory(rows)[0].analyze()
    assert result.kpis['total_mt'].value == D('1.00000000000000000000000000003')
    assert result.kpis['total_mt'].display == '1.00'
    with localcontext() as context:
        context.prec = 4
        assert analytics_factory(rows)[0].analyze().kpis['total_mt'].value == D('1.00000000000000000000000000003')


def test_json_ready_result_and_na_values(analytics_factory, analytics_rows):
    result = analytics_factory(analytics_rows)[0].analyze(Filters(status=('Pending',)))
    payload = result.to_dict()
    json.dumps(payload, allow_nan=False)
    assert payload['kpis']['total_mt']['value'] == '5'
    assert payload['kpis']['average_standard_tat']['value'] is None
    assert payload['kpis']['average_standard_tat']['display'] == 'N/A'
    assert payload['kpis']['average_standard_tat']['state'] == 'unavailable'
    assert payload['charts']['daily_billing_trend']['data'][0]['date'] == '2026-01-04'


def test_preparation_is_snapshot_and_does_not_mutate_phase1(analytics_factory, analytics_rows):
    engine, original = analytics_factory(analytics_rows)
    expected = deepcopy(original)
    first = engine.analyze()
    assert original == expected
    assert original.processed_records[2]['follow_up'] == 'DB'
    assert original.processed_records[3]['follow_up'] == 'CFA'
    original.processed_records[0]['quantity_for_kpi'] = D(999)
    assert engine.analyze().kpis['total_mt'].value == 47
    first.charts.clear()
    first.filter_options.clear()
    assert len(engine.analyze().charts) == 7
    assert len(engine.analyze().filter_options) == 7


def test_phase1_contract_inconsistency_fails_without_reclassification(analytics_factory, analytics_rows):
    _, result = analytics_factory(analytics_rows)
    result.processed_records[0]['operational_status'] = 'invented'
    with pytest.raises(ValueError, match='status'):
        AnalyticsEngine(result)


def test_exception_correction_scope_follows_selection(analytics_factory, analytics_rows):
    engine, _ = analytics_factory(analytics_rows)
    result = engine.analyze(Filters(db=('Alpha DB',)))
    assert not result.validation_exceptions
    assert not result.kpis['total_mt'].provisional
    assert all(c['record_id'] in result.record_ids for c in result.correction_history)
    assert engine.analyze(Filters(db=('Beta DB',))).validation_exceptions
    assert result.source_data_quality['provisional']  # Unfiltered source quality remains available separately.


def test_exact_duplicate_candidates_not_deleted_or_vehicle_deduplicated(analytics_factory, analytics_rows):
    result = analytics_factory([analytics_rows[0], analytics_rows[0]])[0].analyze()
    assert len(result.record_ids) == 2
    assert result.kpis['total_mt'].value == 20
    assert result.kpis['on_time_delivery_records'].value == 2
    assert result.kpis['total_unique_vehicles'].value == 1
    assert result.kpis['total_distributors'].value == 1
    assert result.kpis['total_mt'].provisional
    assert any(e['error_category'] == 'suspected_duplicate_record' for e in result.validation_exceptions)


def test_one_delayed_record_is_counted_without_monthly_allowance(analytics_factory, analytics_rows):
    result = analytics_factory([analytics_rows[1]])[0].analyze()
    assert result.kpis['delayed_delivery_records'].value == 1
    assert result.kpis['on_time_delivery_rate'].value == 0
    assert result.charts['delivery_performance']['data'][1]['value'] == 1


def test_missing_codes_do_not_prevent_name_identity(analytics_factory, analytics_rows):
    rows = [{k: v for k, v in r.items() if k != 'Ship to Party'} for r in analytics_rows[:2]]
    result = analytics_factory(rows)[0].analyze()
    assert result.kpis['total_distributors'].value == 1
    assert result.distributor_traceability[0]['ship_to_party_codes'] == []
    assert result.kpis['total_mt'].value == 30


def test_code_traceability_does_not_impose_name_validation_rules(analytics_factory, analytics_rows):
    rows = [{**analytics_rows[0], 'Ship to Party': 'na'}, analytics_rows[1]]
    engine, phase1 = analytics_factory(rows)
    result = engine.analyze()
    assert result.kpis['total_distributors'].value == 1
    assert result.distributor_traceability[0]['ship_to_party_codes'] == ['002', 'na']
    assert phase1.processed_records[0]['normalized']['ship_to_party'] == 'na'


def test_empty_validated_source_has_valid_empty_analytics(make_csv, analytics_rows):
    path = make_csv([analytics_rows[0]])
    path.write_text(path.read_text().splitlines()[0] + '\n', encoding='utf-8')
    source = process_file(path, analysis_date=date(2026, 1, 31))
    result = AnalyticsEngine(source).analyze()
    assert result.record_ids == ()
    assert result.source_data_quality['empty_dataset']
    assert result.kpis['total_distributors'].value == result.kpis['total_unique_vehicles'].value == 0
    assert all(chart['data'] == [] for chart in result.charts.values())
    json.dumps(result.to_dict(), allow_nan=False)
