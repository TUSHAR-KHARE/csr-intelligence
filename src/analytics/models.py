"""Small analytics contracts, exact quantity sums and JSON-safe presentation."""
from dataclasses import asdict, dataclass, is_dataclass
from datetime import date, datetime
from decimal import Decimal, localcontext


STATUSES = ('Delivered', 'Pending', 'In Transit')
TIMELINESS = ('On Time', 'Delayed')
KPI_LABELS = {
    'total_mt': ('Total MT', 'MT'), 'delivered_mt': ('Delivered MT', 'MT'),
    'pending_mt': ('Pending MT', 'MT'), 'in_transit_mt': ('In Transit MT', 'MT'),
    'outstanding_mt_percentage': ('Outstanding MT percentage', '%'),
    'on_time_delivery_records': ('On-time delivery records', 'records'),
    'delayed_delivery_records': ('Delayed delivery records', 'records'),
    'on_time_delivery_rate': ('On-time delivery rate', '%'),
    'average_standard_tat': ('Average Standard TAT', 'days'),
    'average_actual_tat': ('Average Actual TAT', 'days'),
    'total_unique_vehicles': ('Total unique vehicles', 'vehicles'),
    'total_distributors': ('Total distributors', 'distributors'),
}


def precision(values):
    values = list(values)
    if not values:
        return 34
    return max(34, max(v.adjusted() for v in values) - min(v.as_tuple().exponent for v in values)
               + len(str(len(values))) + 4)


def exact_sum(values):
    values = list(values)
    with localcontext() as context:
        context.prec = precision(values)
        return sum(values, Decimal(0))


def ratio(numerator, denominator, *, percent=False):
    if denominator == 0:
        return None
    with localcontext() as context:
        context.prec = max(34, precision([numerator, denominator]))
        return numerator / denominator * (100 if percent else 1)


def finite_decimal(value):
    # Check the consumed Phase 1 contract, never repair or reclassify its values.
    if isinstance(value, bool) or not isinstance(value, (Decimal, int, float)):
        raise ValueError('Validated numeric evidence is inconsistent with the Phase 1 contract.')
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError('Validated numeric evidence must be finite.')
    return number


def text_value(value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or value.casefold() in {'na', 'n/a', 'none', 'null', 'nan', '-', '--', '?'}:
        return None
    if any(not c.isprintable() and not c.isspace() for c in value):
        return None
    return value


def distributor_identity(value):
    text = text_value(value)
    return ' '.join(text.split()).casefold() if text is not None else None


def json_value(value):
    """Decimals stay exact strings; no NaN/Infinity is emitted to JSON."""
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError('Non-finite values cannot be serialized.')
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if is_dataclass(value):
        return json_value(asdict(value))
    if isinstance(value, dict):
        return {k: json_value(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [json_value(v) for v in value]
    # Source exceptions may contain invalid source floats. Preserve their meaning as text.
    if isinstance(value, float):
        from math import isfinite
        return value if isfinite(value) else str(value)
    return value


@dataclass(frozen=True)
class AnalyticsRow:
    record_id: str
    quantity: Decimal | None
    quantity_exclusion_reason: str | None
    status: str | None
    timeliness: str | None
    standard_tat: Decimal | None
    actual_tat: Decimal | None
    billing_date: date | None
    distributor: str | None
    distributor_label: str | None
    ship_to_party_code: str | None
    city: str | None
    transporter: str | None
    vehicle: str | None
    provisional: bool


@dataclass(frozen=True)
class Filters:
    billing_start: date | None = None
    billing_end: date | None = None
    db: tuple[str | None, ...] | None = None
    city: tuple[str | None, ...] | None = None
    transporter: tuple[str | None, ...] | None = None
    vehicle: tuple[str | None, ...] | None = None
    status: tuple[str | None, ...] | None = None
    timeliness: tuple[str | None, ...] | None = None


@dataclass(frozen=True)
class ChartOptions:
    distributor_top: int | None = 10
    city_top: int | None = 10
    transporter_top: int | None = 3

    def validate(self):
        for value, allowed in ((self.distributor_top, {5, 10}), (self.city_top, {5, 10}),
                               (self.transporter_top, {3})):
            if value is not None and (type(value) is not int or value not in allowed):
                raise ValueError('Unsupported chart limit; use an approved Top-N or None for All.')


@dataclass(frozen=True)
class Metric:
    label: str
    unit: str
    value: Decimal | int | None
    provisional: bool = False
    unavailable_reason: str | None = None
    cohort_records: int | None = None

    @property
    def display(self):
        if self.value is None:
            return 'N/A'
        if isinstance(self.value, int):
            return str(self.value)
        with localcontext() as context:
            context.prec = precision([self.value]) + 4
            return format(self.value, '.2f')


@dataclass
class AnalyticsResult:
    source_metadata: dict
    source_data_quality: dict
    kpis: dict[str, Metric]
    charts: dict
    filter_options: dict
    active_filters: Filters
    record_ids: tuple[str, ...]
    coverage: dict
    distributor_traceability: tuple[dict, ...]
    validation_exceptions: tuple[dict, ...]
    correction_history: tuple[dict, ...]
    warnings: tuple[str, ...]
    source_warnings: tuple[str, ...]
    provisional: bool

    def to_dict(self):
        result = json_value(self)
        for key, metric in self.kpis.items():
            result['kpis'][key]['display'] = metric.display
            result['kpis'][key]['state'] = 'unavailable' if metric.value is None else 'available'
        return result
