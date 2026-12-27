from copy import deepcopy
from datetime import date, datetime
import pytest

from src import ingest_file, process_file, process_source

ANALYSIS = date(2026, 1, 10)


def categories(result):
    return {e['error_category'] for e in result.validation_exceptions}


@pytest.mark.parametrize('lr,db,status,live', [
    (None, None, 'Pending', 'Pending'), ('SYN-LR', None, 'In Transit', 'In Transit'),
    ('SYN-LR', '04-01-2026', 'Delivered', 'On Time'), (None, '04-01-2026', 'Delivered', 'On Time')])
def test_operational_table(make_xlsx, row, lr, db, status, live):
    row.update({'LR No.': lr, 'DB Delivery Date': db, 'Status': None, 'Live Status': None})
    result = process_file(make_xlsx([row]), analysis_date=ANALYSIS)
    rec = result.processed_records[0]
    assert rec['operational_status'] == status
    assert rec['live_status'] == live
    assert rec['status'] == ('Delivered' if status == 'Delivered' else 'Pending')
    assert not result.validation_exceptions
    assert rec['follow_up'] == {'Pending': 'CFA', 'In Transit': 'DB'}.get(status)
    assert 'missing_lr' not in categories(result)


@pytest.mark.parametrize('db,delay,live', [('03-01-2026', -1, 'On Time'),
                                         ('04-01-2026', 0, 'On Time'),
                                         ('06-01-2026', 2, 'Delayed')])
def test_completed_tat_and_delay(make_xlsx, row, db, delay, live):
    row['DB Delivery Date'] = db
    result = process_file(make_xlsx([row]), analysis_date=ANALYSIS)
    rec = result.processed_records[0]
    assert rec['derived']['expected_delivery_date'] == datetime(2026, 1, 4)
    assert rec['derived']['actual_tat'] == delay + 3
    assert rec['derived']['delivery_delay'] == delay
    assert rec['timeliness'] == live
    assert rec['tat_applicability'] == 'applicable'
    assert rec['delivery_delay_valid']
    assert not result.validation_exceptions


def test_status_corrections_are_not_actionable(make_csv, row):
    row.update({'DB Delivery Date': '06-01-2026', 'Status': ' in-transit ', 'Live Status': 'on-time'})
    result = process_file(make_csv([row]), analysis_date=ANALYSIS)
    rec = result.processed_records[0]
    assert rec['status'] == 'Delivered' and rec['live_status'] == 'Delayed'
    assert not result.validation_exceptions
    assert any(c['field'] == 'live_status' and c['corrected_value'] == 'Delayed'
               for c in result.correction_history)


def test_delivered_claim_missing_db_not_downgraded(make_xlsx, row):
    row['DB Delivery Date'] = None
    result = process_file(make_xlsx([row]), analysis_date=ANALYSIS)
    rec = result.processed_records[0]
    assert rec['operational_status'] is None and rec['status'] is None
    assert rec['tat_applicability'] == 'unclassified'
    assert rec['normalized']['status'] == 'Delivered'
    assert 'delivered_without_db_date' in categories(result)
    assert not any(c['field'] == 'status' and c['corrected_value'] == 'Pending'
                   for c in result.correction_history)


@pytest.mark.parametrize('db', ['31-02-2026', '-', '2026-01-04'])
def test_invalid_db_is_not_blank_or_transit(make_xlsx, row, db):
    row.update({'DB Delivery Date': db, 'Status': 'Pending', 'Live Status': 'In Transit'})
    result = process_file(make_xlsx([row]), analysis_date=ANALYSIS)
    assert result.processed_records[0]['operational_status'] is None
    assert result.processed_records[0]['tat_applicability'] == 'unclassified'
    assert result.validation_exceptions


@pytest.mark.parametrize('field,value,category', [('Billing Date', None, 'missing_date'),
                                                ('Billing Date', '31/02/2026', 'invalid_calendar_date'),
                                                ('DB Delivery Date', '31-12-2025', 'delivery_before_billing'),
                                                ('DB Delivery Date', '11-01-2026', 'future_actual_delivery')])
def test_actionable_dates(make_xlsx, row, field, value, category):
    row[field] = value
    result = process_file(make_xlsx([row]), analysis_date=ANALYSIS)
    assert category in categories(result)
    assert result.processed_records[0]['derived']['actual_tat'] is None
    assert result.processed_records[0]['timeliness'] is None


@pytest.mark.parametrize('value', [None, -1, 'unknown', float('inf')])
def test_invalid_standard_tat_preserves_completion_unclassified_timeliness(make_csv, row, value):
    row['Standard TAT'] = value
    result = process_file(make_csv([row]), analysis_date=ANALYSIS)
    rec = result.processed_records[0]
    assert rec['operational_status'] == 'Delivered'
    assert rec['derived']['actual_tat'] == 3
    assert rec['derived']['expected_delivery_date'] is None
    assert rec['derived']['delivery_delay'] is None
    assert rec['live_status'] is None
    assert result.validation_exceptions


def test_pending_calculations_not_zero_and_cached_negatives_preserved(make_xlsx, row):
    row.update({'DB Delivery Date': None, 'Status': 'Pending', 'Live Status': 'In Transit'})
    result = process_file(make_xlsx([row]), analysis_date=ANALYSIS)
    rec = result.processed_records[0]
    assert rec['tat_applicability'] == 'not_applicable'
    assert rec['derived']['actual_tat'] is None
    assert rec['derived']['delivery_delay'] is None
    assert rec['normalized']['actual_tat'] == -12345
    assert rec['normalized']['delivery_delay'] == -12348
    assert not any('overdue' in k for k in rec)
    assert not any(c['field'] in {'actual_tat', 'delivery_delay', 'expected_delivery_date', 'delivery_date'}
                   for c in result.correction_history)


@pytest.mark.parametrize('value', [0, -1, None, '', 'bad', 'NaN', 'Infinity'])
def test_bad_quantity_retained_and_excluded(make_csv, row, value):
    row['Qty in MT'] = value
    result = process_file(make_csv([row]), analysis_date=ANALYSIS)
    rec = result.processed_records[0]
    assert rec['quantity_for_kpi'] is None and not rec['quantity_valid']
    assert result.counts['invalid_quantity_records'] == 1
    assert result.data_quality['quantity_results_provisional']
    assert result.counts['candidate_records'] == result.counts['processed_records'] == 1
    error = next(e for e in result.validation_exceptions if e['field'] == 'qty_mt')
    assert error['source_record_position'] == 2
    assert error['worksheet'] is None and error['cell_reference'] is None


def test_exception_and_correction_excel_provenance(make_xlsx, row):
    row['Qty in MT'] = 0
    row['Status'] = ' pending '
    result = process_file(make_xlsx([row]), analysis_date=ANALYSIS)
    error = next(e for e in result.validation_exceptions if e['field'] == 'qty_mt')
    assert error['original_column_name'] == 'Qty in MT'
    assert error['original_column_position'] == 4
    assert error['cell_reference'] == 'D2' and error['original_row_number'] == 2
    assert error['original_value'] == 0
    assert error['business_identifiers']['billing_document'] == '000007'
    assert error['recommended_action']
    assert result.processed_records[0]['verification_follow_up'] == 'CFA or Manager verification'
    assert any(c['cell_reference'] == 'F2' for c in result.correction_history if c['field'] == 'status')


def test_repeated_identifiers_are_not_errors_or_deletion(make_xlsx, row):
    other = {**row, 'Qty in MT': '2'}
    result = process_file(make_xlsx([row, other]), analysis_date=ANALYSIS)
    assert len(result.original_records) == len(result.processed_records) == 2
    assert not result.validation_exceptions
    assert all(r['quantity_for_kpi'] > 0 for r in result.processed_records)


def test_exact_repeated_records_flagged_but_retained(make_xlsx, row):
    result = process_file(make_xlsx([row, row]), analysis_date=ANALYSIS)
    assert len(result.processed_records) == 2
    assert categories(result) == {'suspected_duplicate_record'}
    error = result.validation_exceptions[0]
    assert error['related_record_id'] == result.original_records[0].record_id


def test_invalid_lr_is_not_ordinary_missing(make_xlsx, row):
    row.update({'LR No.': 'N/A', 'DB Delivery Date': None, 'Status': 'Pending', 'Live Status': 'In Transit'})
    result = process_file(make_xlsx([row]), analysis_date=ANALYSIS)
    assert result.processed_records[0]['dispatch_evidence'] == 'ambiguous'
    assert result.processed_records[0]['operational_status'] is None
    assert categories(result) == {'ambiguous_dispatch_evidence'}


def test_source_integrity_determinism_and_delivery_E_exemption(make_xlsx, row):
    path = make_xlsx([row])
    before = path.read_bytes()
    source = ingest_file(path)
    original = deepcopy(source)
    first = process_source(source, analysis_date=ANALYSIS)
    second = process_source(source, analysis_date=ANALYSIS)
    assert first == second
    assert source == original and path.read_bytes() == before
    assert first.processed_records[0]['normalized']['delivery_date'] == '  do not alter E  '
    assert not any(c['field'] == 'delivery_date' for c in first.correction_history)


def test_explicit_analysis_date_required(make_xlsx, row):
    with pytest.raises(ValueError, match='analysis_date'):
        process_file(make_xlsx([row]), analysis_date=datetime(2026, 1, 10))


def test_optional_status_columns_can_be_derived(make_xlsx, row):
    row.pop('Status')
    row.pop('Live Status')
    result = process_file(make_xlsx([row]), analysis_date=ANALYSIS)
    assert result.processed_records[0]['status'] == 'Delivered'
    status_correction = next(c for c in result.correction_history if c['field'] == 'status')
    assert status_correction['original_column_position'] is None
    assert status_correction['cell_reference'] is None


def test_missing_billing_without_dispatch_is_unclassified(make_xlsx, row):
    row.update({'Billing Date': None, 'DB Delivery Date': None, 'LR No.': None,
                'Status': None, 'Live Status': None})
    result = process_file(make_xlsx([row]), analysis_date=ANALYSIS)
    assert result.processed_records[0]['operational_status'] is None
    assert result.data_quality['status_results_provisional']
    assert result.data_quality['quantity_results_provisional']


@pytest.mark.parametrize('field', ['DB Delivery Date', 'LR No.', 'Qty in MT', 'Standard TAT'])
def test_uncached_critical_formula_is_invalid_not_blank(make_xlsx, row, field):
    row[field] = '=1+2'
    result = process_file(make_xlsx([row]), analysis_date=ANALYSIS)
    assert result.validation_exceptions
    if field in {'DB Delivery Date', 'LR No.'}:
        row['DB Delivery Date'] = None if field == 'LR No.' else '=1+2'
        row['Status'] = 'Pending'
        row['Live Status'] = 'In Transit'
        result = process_file(make_xlsx([row]), analysis_date=ANALYSIS)
        assert result.processed_records[0]['operational_status'] is None


def test_error_cell_and_exception_formula_provenance(make_xlsx, row):
    row['Qty in MT'] = '#DIV/0!'
    result = process_file(make_xlsx([row]), analysis_date=ANALYSIS)
    assert not result.processed_records[0]['quantity_valid']
    assert 'unavailable_formula_result' in categories(result)


def test_very_large_standard_tat_does_not_crash(make_csv, row):
    row['Standard TAT'] = '1e1000'
    result = process_file(make_csv([row]), analysis_date=ANALYSIS)
    assert 'expected_date_out_of_range' in categories(result)
    assert result.processed_records[0]['derived']['expected_delivery_date'] is None


def test_fractional_standard_tat_retains_elapsed_days(make_xlsx, row):
    row.update({'Standard TAT': '1.5', 'DB Delivery Date': datetime(2026, 1, 2, 12),
                'Billing Date': datetime(2026, 1, 1)})
    result = process_file(make_xlsx([row]), analysis_date=ANALYSIS)
    rec = result.processed_records[0]
    assert rec['derived']['actual_tat'] == 1.5
    assert rec['derived']['expected_delivery_date'] == datetime(2026, 1, 2, 12)
    assert rec['derived']['delivery_delay'] == 0


def test_formatting_history_chains_without_actionable_errors(make_xlsx, row):
    row['Billing Date'] = ' 01-01-2026 '
    row['Live Status'] = ' on-time '
    result = process_file(make_xlsx([row]), analysis_date=ANALYSIS)
    history = [c for c in result.correction_history if c['field'] == 'billing_date']
    assert len(history) == 2
    assert history[0]['corrected_value'] == history[1]['previous_effective_value']
    assert not result.validation_exceptions


def test_explicit_analysis_date_changes_future_delivery_validity(make_xlsx, row):
    path = make_xlsx([row])
    early = process_file(path, analysis_date=date(2026, 1, 3))
    later = process_file(path, analysis_date=date(2026, 1, 4))
    assert 'future_actual_delivery' in categories(early)
    assert not later.validation_exceptions
    assert later.processed_records[0]['operational_status'] == 'Delivered'
