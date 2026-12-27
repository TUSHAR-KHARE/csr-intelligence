"""Seven deterministic chart datasets, with omissions and exclusions disclosed."""
from collections import defaultdict

from .models import STATUSES, TIMELINESS, exact_sum


def _quantity_chart(rows, attr, title, limit, labels=None):
    groups = defaultdict(list)
    excluded = []
    for row in rows:
        if row.quantity is not None:
            key = getattr(row, attr)
            if key is None:
                excluded.append(row)
            else:
                groups[key].append(row)
    totals = [(key, exact_sum(r.quantity for r in group)) for key, group in groups.items()]
    # Negating Decimal under the global context can round very precise quantities.
    totals.sort(key=lambda item: (item[0].casefold(), item[0]))
    totals.sort(key=lambda item: item[1], reverse=True)
    shown = totals if limit is None else totals[:limit]
    data = []
    for key, value in shown:
        item = {'key': key, 'label': labels[key] if labels else key, 'value': value}
        if attr == 'distributor':
            item['ship_to_party_codes'] = sorted({r.ship_to_party_code for r in groups[key]
                                                 if r.ship_to_party_code is not None})
        data.append(item)
    return {'label': title, 'unit': 'MT', 'data': data, 'limit': limit,
            'grouped_mt': exact_sum(v for _, v in totals), 'shown_mt': exact_sum(v for _, v in shown),
            'omitted_mt': exact_sum(v for _, v in totals[len(shown):]),
            'unidentified_mt': exact_sum(r.quantity for r in excluded),
            'unidentified_records': sum(getattr(r, attr) is None for r in rows),
            'invalid_quantity_records': sum(r.quantity is None for r in rows),
            'omitted_groups': len(totals) - len(shown)}


def calculate_charts(rows, kpis, coverage, availability, labels, options):
    options.validate()
    valid = [r for r in rows if r.quantity is not None]
    status_values = [kpis[key].value for key in ('delivered_mt', 'pending_mt', 'in_transit_mt')]
    charts = {
        'delivery_status': {'label': 'Delivery Status', 'unit': 'MT',
                            'data': [{'label': s, 'value': v} for s, v in zip(STATUSES, status_values)]
                            if any(r.status is not None for r in valid) else [],
                            'unclassified_mt': coverage['quantity']['unclassified_mt'],
                            'invalid_quantity_records': coverage['invalid_quantity_records']},
        'delivery_performance': {'label': 'Delivery Performance', 'unit': 'records',
                                 'data': [{'label': label, 'value': kpis[key].value} for label, key in zip(
                                     TIMELINESS, ('on_time_delivery_records', 'delayed_delivery_records'))]
                                 if coverage['valid_timeliness_records'] else [],
                                 'unclassified_delivered_records': coverage['unclassified_delivered_timeliness_records'],
                                 'undelivered_records': sum(r.status in {'Pending', 'In Transit'} for r in rows),
                                 'unclassified_operational_records': coverage['unclassified_operational_records']},
        'tat_comparison': {'label': 'TAT Comparison', 'unit': 'days',
                           'data': [{'label': kpis[key].label, 'value': kpis[key].value}
                                    for key in ('average_standard_tat', 'average_actual_tat')]
                           if coverage['tat_cohort_records'] else [],
                           'cohort_records': coverage['tat_cohort_records'],
                           'excluded_delivered_records': coverage['excluded_delivered_tat_records']},
    }
    days = defaultdict(list)
    for row in valid:
        if row.billing_date is not None:
            days[row.billing_date].append(row.quantity)
    charts['daily_billing_trend'] = {
        'label': 'Daily Billing Trend', 'unit': 'MT',
        'data': [{'date': day, 'value': exact_sum(days[day])} for day in sorted(days)],
        'missing_billing_date_mt': exact_sum(r.quantity for r in valid if r.billing_date is None),
        'invalid_quantity_records': coverage['invalid_quantity_records'],
    }
    charts['distributor_analysis'] = _quantity_chart(rows, 'distributor', 'Distributor Analysis',
                                                    options.distributor_top, labels)
    charts['city_analysis'] = _quantity_chart(rows, 'city', 'City Analysis', options.city_top)
    groups = defaultdict(list)
    for row in rows:
        if row.transporter is not None:
            groups[row.transporter].append(row)
    ordered = sorted(groups, key=lambda key: (key.casefold(), key))
    ordered.sort(key=lambda key: len(groups[key]), reverse=True)
    shown = ordered if options.transporter_top is None else ordered[:options.transporter_top]
    data = []
    for key in shown:
        group = groups[key]
        counts = {label: 0 for label in (*TIMELINESS, 'In Transit', 'Pending')}
        unclassified = 0
        for row in group:
            category = row.timeliness if row.status == 'Delivered' else row.status
            if category in counts:
                counts[category] += 1
            else:
                unclassified += 1
        data.append({'key': key, 'label': key, 'counts': counts,
                     'unclassified_records': unclassified, 'total_records': len(group)})
    charts['transporter_performance'] = {
        'label': 'Transporter Performance', 'unit': 'records', 'data': data,
        'series': [*TIMELINESS, 'In Transit', 'Pending'], 'limit': options.transporter_top,
        'grouped_records': sum(len(g) for g in groups.values()),
        'shown_records': sum(len(groups[k]) for k in shown),
        'omitted_records': sum(len(groups[k]) for k in ordered[len(shown):]),
        'unidentified_transporter_records': sum(r.transporter is None for r in rows),
        'unclassified_status_records': coverage['unclassified_operational_records'],
        'unclassified_timeliness_records': coverage['unclassified_delivered_timeliness_records'],
        'omitted_groups': len(ordered) - len(shown),
    }
    for chart, dimension in (('distributor_analysis', 'db'), ('city_analysis', 'city'),
                             ('transporter_performance', 'transporter'), ('daily_billing_trend', 'billing_date')):
        charts[chart]['available'] = availability[dimension]
        charts[chart]['unavailable_reason'] = None if availability[dimension] else 'source_column_unavailable'
    return charts
