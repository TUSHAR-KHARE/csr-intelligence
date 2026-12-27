from datetime import date, datetime
from decimal import Decimal

import pytest

from src.analytics import ChartOptions, Filters


@pytest.mark.parametrize('filters,expected_indices', [
    (Filters(billing_start=date(2026, 1, 2), billing_end=date(2026, 1, 3)), (1, 2)),
    (Filters(db=(' ALPHA   db ',)), (0, 1)),
    (Filters(city=('City A',)), (0, 1)),
    (Filters(transporter=('Carrier A',)), (0, 2, 5)),
    (Filters(vehicle=('V-1',)), (0, 1)),
    (Filters(status=('Delivered',)), (0, 1, 4, 5)),
    (Filters(timeliness=('On Time',)), (0, 4)),
])
def test_every_approved_filter(analytics_factory, analytics_rows, filters, expected_indices):
    engine, source = analytics_factory(analytics_rows)
    result = engine.analyze(filters)
    assert result.record_ids == tuple(source.processed_records[i]['record_id'] for i in expected_indices)


def test_and_logic_inclusive_boundaries_and_shared_population(analytics_factory, analytics_rows):
    engine, _ = analytics_factory(analytics_rows)
    result = engine.analyze(Filters(
        billing_start=date(2026, 1, 2), billing_end=date(2026, 1, 2), db=('alpha db',),
        city=('City A',), transporter=('Carrier B',), vehicle=('V-1',),
        status=('Delivered',), timeliness=('Delayed',)))
    assert len(result.record_ids) == 1
    assert result.kpis['total_mt'].value == 20
    assert result.kpis['on_time_delivery_rate'].value == 0
    assert result.kpis['average_actual_tat'].value == 4
    for chart in ('distributor_analysis', 'city_analysis', 'daily_billing_trend'):
        assert result.charts[chart]['data'][0]['value'] == 20
    assert result.charts['transporter_performance']['data'][0]['counts']['Delayed'] == 1


def test_multiple_values_or_within_dimension_and_and_between_dimensions(analytics_factory, analytics_rows):
    engine, _ = analytics_factory(analytics_rows)
    result = engine.analyze(Filters(db=('alpha db', 'beta db'), status=('Delivered',)))
    assert len(result.record_ids) == 3


def test_empty_results_and_reset(analytics_factory, analytics_rows):
    engine, _ = analytics_factory(analytics_rows)
    baseline = engine.analyze().to_dict()
    empty = engine.analyze(Filters(db=('No matching synthetic name',)))
    assert empty.record_ids == ()
    assert empty.kpis['total_mt'].value == 0
    assert empty.kpis['outstanding_mt_percentage'].value is None
    assert empty.kpis['on_time_delivery_rate'].value is None
    assert empty.kpis['average_actual_tat'].value is None
    assert all(chart['data'] == [] for chart in empty.charts.values())
    assert engine.analyze(Filters()).to_dict() == baseline
    assert engine.analyze().to_dict() == baseline


def test_filter_options_are_global_searchable_and_not_additional_dimensions(analytics_factory, analytics_rows):
    engine, _ = analytics_factory(analytics_rows)
    result = engine.analyze(Filters(db=('alpha db',)))
    assert set(result.filter_options) == {'db', 'city', 'transporter', 'vehicle', 'status', 'timeliness', 'billing_date'}
    assert len(result.filter_options['db']['options']) == 4
    assert len([v for v in result.filter_options['db']['options'] if v['value'] == 'alpha db']) == 1
    assert result.filter_options['billing_date']['minimum'] == date(2026, 1, 1)
    assert result.filter_options['billing_date']['maximum'] == date(2026, 1, 4)


def test_missing_optional_dimensions_are_unavailable(analytics_factory, analytics_rows):
    rows = [{k: v for k, v in r.items() if k not in {
        'Ship to Party Name', 'Ship to Party', 'Ship to Party City', 'Forwarding Agent Name', 'Vehicle No'}}
        for r in analytics_rows]
    engine, _ = analytics_factory(rows)
    result = engine.analyze()
    assert result.kpis['total_distributors'].value is None
    assert result.kpis['total_unique_vehicles'].value is None
    assert set(result.coverage['unavailable_dimensions']) == {'db', 'city', 'transporter', 'vehicle'}
    for dimension in ('db', 'city', 'transporter', 'vehicle'):
        assert result.filter_options[dimension] == {'available': False, 'options': []}
    for chart in ('distributor_analysis', 'city_analysis', 'transporter_performance'):
        assert not result.charts[chart]['available']
        assert result.charts[chart]['data'] == []
    filtered = engine.analyze(Filters(db=('Synthetic name',)))
    assert filtered.record_ids == ()
    assert any('Requested filter dimension is unavailable' in w for w in filtered.warnings)


def test_missing_values_selectable_without_becoming_entities(analytics_factory, analytics_rows):
    row = {**analytics_rows[0], 'Ship to Party Name': None, 'Vehicle No': None}
    engine, _ = analytics_factory([row])
    result = engine.analyze(Filters(db=(None,), vehicle=(None,)))
    assert len(result.record_ids) == 1
    assert result.kpis['total_distributors'].value == 0
    assert result.filter_options['db']['options'] == [{'value': None, 'label': 'Unidentified'}]


@pytest.mark.parametrize('filters', [
    Filters(billing_start='01-01-2026'), Filters(billing_end=datetime(2026, 1, 1)),
    Filters(billing_start=date(2026, 1, 2), billing_end=date(2026, 1, 1)),
    Filters(db='alpha'), Filters(city=()), Filters(vehicle=(123,)), Filters(db=(' ',)),
    Filters(status=('On Time',)), Filters(timeliness=('Early Delivery',)), {'db': ['alpha']},
])
def test_invalid_filters_rejected(analytics_factory, analytics_rows, filters):
    engine, _ = analytics_factory(analytics_rows)
    with pytest.raises(ValueError):
        engine.analyze(filters)


@pytest.mark.parametrize('options', [ChartOptions(distributor_top=3), ChartOptions(city_top=7),
                                    ChartOptions(transporter_top=10), ChartOptions(transporter_top=True),
                                    ChartOptions(city_top='All'), {}])
def test_invalid_chart_options_rejected(analytics_factory, analytics_rows, options):
    with pytest.raises(ValueError):
        analytics_factory(analytics_rows)[0].analyze(chart_options=options)


def test_exact_seven_chart_contracts_and_reconciliation(analytics_factory, analytics_rows):
    result = analytics_factory(analytics_rows)[0].analyze()
    charts = result.charts
    assert set(charts) == {'delivery_status', 'delivery_performance', 'tat_comparison',
                           'daily_billing_trend', 'distributor_analysis', 'city_analysis', 'transporter_performance'}
    assert [x['label'] for x in charts['delivery_status']['data']] == ['Delivered', 'Pending', 'In Transit']
    assert sum(x['value'] for x in charts['delivery_status']['data']) == result.kpis['total_mt'].value
    assert sum(x['value'] for x in charts['delivery_performance']['data']) == result.coverage['valid_timeliness_records']
    assert charts['tat_comparison']['cohort_records'] == result.kpis['average_actual_tat'].cohort_records
    assert charts['daily_billing_trend']['unit'] == charts['distributor_analysis']['unit'] == charts['city_analysis']['unit'] == 'MT'
    assert charts['transporter_performance']['unit'] == charts['delivery_performance']['unit'] == 'records'
    assert charts['tat_comparison']['unit'] == 'days'
    for key in ('city_analysis', 'distributor_analysis'):
        chart = charts[key]
        assert chart['shown_mt'] + chart['omitted_mt'] + chart['unidentified_mt'] == result.kpis['total_mt'].value


def test_transporter_mutually_exclusive_categories_and_unclassified(analytics_factory, analytics_rows):
    result = analytics_factory(analytics_rows)[0].analyze()
    chart = result.charts['transporter_performance']
    carrier = next(v for v in chart['data'] if v['key'] == 'Carrier A')
    assert carrier['counts'] == {'On Time': 1, 'Delayed': 0, 'In Transit': 1, 'Pending': 0}
    assert carrier['unclassified_records'] == 1
    assert carrier['total_records'] == 3
    assert chart['unclassified_timeliness_records'] == 1
    assert chart['shown_records'] + chart['omitted_records'] + chart['unidentified_transporter_records'] == len(result.record_ids)
    assert all(sum(v['counts'].values()) + v['unclassified_records'] == v['total_records'] for v in chart['data'])


def test_unresolved_status_not_forced_into_transporter_category(analytics_factory, analytics_rows):
    unknown = {**analytics_rows[2], 'Status': 'Delivered'}
    result = analytics_factory([unknown])[0].analyze()
    chart = result.charts['transporter_performance']
    assert sum(chart['data'][0]['counts'].values()) == 0
    assert chart['data'][0]['unclassified_records'] == chart['unclassified_status_records'] == 1


def test_missing_transporter_is_disclosed(analytics_factory, analytics_rows):
    result = analytics_factory([{**analytics_rows[0], 'Forwarding Agent Name': None}])[0].analyze()
    chart = result.charts['transporter_performance']
    assert chart['data'] == []
    assert chart['unidentified_transporter_records'] == 1


def test_chronological_billing_and_missing_date_exclusion(analytics_factory, analytics_rows):
    rows = [analytics_rows[3], analytics_rows[1], analytics_rows[0],
            {**analytics_rows[5], 'Billing Date': None}]
    result = analytics_factory(rows)[0].analyze()
    chart = result.charts['daily_billing_trend']
    assert [v['date'] for v in chart['data']] == [date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 4)]
    assert chart['missing_billing_date_mt'] == 7
    assert sum(v['value'] for v in chart['data']) + chart['missing_billing_date_mt'] == result.kpis['total_mt'].value


@pytest.mark.parametrize('top', [5, 10, None])
def test_top_n_mt_groups_and_kpi_independence(analytics_factory, analytics_rows, top):
    rows = [{**analytics_rows[0], 'Ship to Party Name': f'Synthetic DB {i:02}',
             'Ship to Party': f'SYN-{i:02}', 'Ship to Party City': f'City {i:02}',
             'Billing Document': f'B-{i:02}', 'Qty in MT': str(i+1)} for i in range(12)]
    engine, _ = analytics_factory(rows)
    result = engine.analyze(chart_options=ChartOptions(distributor_top=top, city_top=top))
    assert result.kpis == engine.analyze(chart_options=ChartOptions(distributor_top=None, city_top=None)).kpis
    for key in ('distributor_analysis', 'city_analysis'):
        chart = result.charts[key]
        assert len(chart['data']) == (top if top is not None else 12)
        values = [v['value'] for v in chart['data']]
        assert values == sorted(values, reverse=True)
        assert chart['shown_mt'] + chart['omitted_mt'] == 78


@pytest.mark.parametrize('top', [3, None])
def test_top_transporter_groups_and_record_count_ranking(analytics_factory, analytics_rows, top):
    rows = [{**analytics_rows[0], 'Forwarding Agent Name': f'Carrier {i:02}',
             'Billing Document': f'B-{i:02}'} for i in range(6)]
    rows += [{**analytics_rows[1], 'Forwarding Agent Name': 'Carrier 05'}]
    result = analytics_factory(rows)[0].analyze(chart_options=ChartOptions(transporter_top=top))
    chart = result.charts['transporter_performance']
    assert len(chart['data']) == (top if top else 6)
    assert chart['data'][0]['key'] == 'Carrier 05'
    assert chart['shown_records'] + chart['omitted_records'] == 7


def test_deterministic_tie_handling_independent_of_input_order(analytics_factory, analytics_rows):
    rows = [{**analytics_rows[0], 'Ship to Party Name': f'DB {i:02}', 'Ship to Party City': f'City {i:02}',
             'Forwarding Agent Name': f'Carrier {i:02}', 'Billing Document': f'B-{i:02}'}
            for i in range(11, -1, -1)]
    first = analytics_factory(rows)[0].analyze()
    second = analytics_factory(list(reversed(rows)))[0].analyze()
    assert first.charts == second.charts
    assert first.charts['distributor_analysis']['data'][0]['key'] == 'db 00'
    assert first.charts['city_analysis']['data'][0]['key'] == 'City 00'
    assert first.charts['transporter_performance']['data'][0]['key'] == 'Carrier 00'


def test_filters_apply_before_top_n(analytics_factory, analytics_rows):
    rows = [{**analytics_rows[0], 'Ship to Party Name': f'DB {i:02}', 'Ship to Party City': f'City {i:02}',
             'Qty in MT': str(i+1), 'Billing Document': f'B-{i:02}'} for i in range(15)]
    result = analytics_factory(rows)[0].analyze(Filters(city=('City 00',)))
    assert result.kpis['total_mt'].value == 1
    assert result.charts['distributor_analysis']['data'][0]['key'] == 'db 00'


def test_precise_quantity_ranking_is_not_rounded_before_sorting(analytics_factory, analytics_rows):
    rows = [{**analytics_rows[0], 'Ship to Party Name': 'DB A', 'Qty in MT': '1.00000000000000000000000000001'},
            {**analytics_rows[1], 'Ship to Party Name': 'DB B', 'Qty in MT': '1.00000000000000000000000000002'}]
    result = analytics_factory(rows)[0].analyze()
    assert [v['key'] for v in result.charts['distributor_analysis']['data']] == ['db b', 'db a']


def test_missing_timeliness_option_does_not_label_undelivered_rows_as_errors(analytics_factory, analytics_rows):
    result = analytics_factory(analytics_rows[2:4])[0].analyze()
    assert result.filter_options['timeliness']['options'] == [
        {'value': None, 'label': 'Unclassified / Not applicable'}]
    assert result.coverage['unclassified_delivered_timeliness_records'] == 0
    assert not result.validation_exceptions
