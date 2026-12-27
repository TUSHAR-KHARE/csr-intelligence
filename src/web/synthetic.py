"""Reproducible, independently invented CSR demo. Never reads real data."""
import csv
from datetime import date, timedelta
from io import StringIO
from random import Random

from ..ingestion.schema import LABELS

DEMO_DATE = date(2026, 1, 31)


def demo_csv(seed=3103):
    rng = Random(seed)
    stream = StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=list(LABELS.values()))
    writer.writeheader()
    for i in range(72):
        billing = date(2026, 1, 1) + timedelta(days=i % 20)
        completed = i % 6 not in (0, 1)
        elapsed = (2, 3, 5)[i % 3]
        writer.writerow({
            'Billing Date': billing.strftime('%d-%m-%Y'),
            'Delivery Date': 'preserved synthetic source field',
            'DB Delivery Date': (billing + timedelta(days=elapsed)).strftime('%d-%m-%Y') if completed else '',
            'LR No.': '' if i % 6 == 0 else f'SYN-LR-{i:04}',
            'Qty in MT': '0' if i == 4 else f'{rng.randint(125, 2875)/1000:.3f}',
            'Standard TAT': '' if i == 5 else 3,
            'Ship to Party Name': '' if i == 11 else (f'SYNTHETIC Distributor {i % 12:02}' if (i // 12) % 2 else
                                                     f' synthetic  distributor {i % 12:02} '),
            'Ship to Party': f'SYN-CODE-{i % 24:03}',
            'Ship to Party City': f'SYNTHETIC City {i % 8:02}',
            'Forwarding Agent Name': f'SYNTHETIC Carrier {i % 6:02}',
            'Vehicle No': f'SYN-VEH-{i % 18:03}',
            'Billing Document': f'SYN-BILL-{i:04}',
        })
    return stream.getvalue().encode('utf-8')
