"""Exactly twelve owner-approved dashboard KPIs; coverage is separate metadata."""
from decimal import Decimal, localcontext

from .models import KPI_LABELS, Metric, STATUSES, exact_sum, precision, ratio


def calculate_kpis(rows, availability, *, suspected_duplicates=False):
    valid = [r for r in rows if r.quantity is not None]
    total = exact_sum(r.quantity for r in valid)
    status_mt = {status: exact_sum(r.quantity for r in valid if r.status == status) for status in STATUSES}
    unidentified_mt = exact_sum(r.quantity for r in valid if r.status is None)
    outstanding = exact_sum([status_mt['Pending'], status_mt['In Transit']])
    invalid_qty = len(rows) - len(valid)
    quantity_provisional = bool(invalid_qty or unidentified_mt or suspected_duplicates)
    percentage = ratio(outstanding, total, percent=True) if not unidentified_mt else None
    with localcontext() as context:
        context.prec = precision([total, outstanding]) + 4
        within_limit = outstanding * 10 <= total if percentage is not None else None
    delivered = [r for r in rows if r.status == 'Delivered']
    timed = [r for r in delivered if r.timeliness is not None]
    on_time = sum(r.timeliness == 'On Time' for r in timed)
    delayed = sum(r.timeliness == 'Delayed' for r in timed)
    unmatched_timeliness = len(delivered) - len(timed)
    tat = [r for r in delivered if r.standard_tat is not None and r.actual_tat is not None]
    means = [ratio(exact_sum(getattr(r, key) for r in tat), Decimal(len(tat)))
             for key in ('standard_tat', 'actual_tat')]
    missing_vehicles = sum(r.vehicle is None for r in rows)
    missing_distributors = sum(r.distributor is None for r in rows)
    kpis = {}

    def put(key, value, provisional=False, reason=None, cohort=None):
        label, unit = KPI_LABELS[key]
        kpis[key] = Metric(label, unit, value, provisional, reason if value is None else None, cohort)

    put('total_mt', total, quantity_provisional, cohort=len(valid))
    for status, key in [('Delivered', 'delivered_mt'), ('Pending', 'pending_mt'), ('In Transit', 'in_transit_mt')]:
        put(key, status_mt[status], quantity_provisional,
            cohort=sum(r.status == status for r in valid))
    put('outstanding_mt_percentage', percentage, quantity_provisional,
        'unresolved_operational_status_quantity' if unidentified_mt else 'zero_total_mt')
    timing_provisional = bool(unmatched_timeliness or suspected_duplicates)
    put('on_time_delivery_records', on_time, timing_provisional, cohort=len(timed))
    put('delayed_delivery_records', delayed, timing_provisional, cohort=len(timed))
    put('on_time_delivery_rate', ratio(Decimal(on_time), Decimal(len(timed)), percent=True),
        timing_provisional, 'no_delivered_records_with_valid_timeliness', len(timed))
    for key, mean in zip(('average_standard_tat', 'average_actual_tat'), means):
        put(key, mean, bool(len(delivered) != len(tat) or suspected_duplicates),
            'no_completed_records_with_both_tat_values', len(tat))
    put('total_unique_vehicles', len({r.vehicle for r in rows if r.vehicle is not None})
        if availability['vehicle'] else None, bool(missing_vehicles), 'vehicle_column_unavailable')
    put('total_distributors', len({r.distributor for r in rows if r.distributor is not None})
        if availability['db'] else None, bool(missing_distributors), 'distributor_name_column_unavailable')
    assert tuple(kpis) == tuple(KPI_LABELS)
    coverage = {
        'selected_records': len(rows), 'valid_quantity_records': len(valid), 'invalid_quantity_records': invalid_qty,
        'quantity': {'total_mt': total, 'classified_mt': exact_sum(status_mt.values()),
                     'unclassified_mt': unidentified_mt, 'outstanding_mt': outstanding,
                     'outstanding_limit_percentage': Decimal(10), 'outstanding_within_limit': within_limit},
        'delivered_records': len(delivered), 'valid_timeliness_records': len(timed),
        'unclassified_delivered_timeliness_records': unmatched_timeliness,
        'unclassified_operational_records': sum(r.status is None for r in rows),
        'tat_cohort_records': len(tat), 'excluded_delivered_tat_records': len(delivered) - len(tat),
        'unidentified_vehicle_records': missing_vehicles,
        'unidentified_distributor_records': missing_distributors,
        'unidentified_distributor_mt': exact_sum(r.quantity for r in valid if r.distributor is None),
        'standard_tat_policy_verified': False,
    }
    return kpis, coverage
