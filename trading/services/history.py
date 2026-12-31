"""Vehicle History red-flag analysis and sandbox example report service."""

FICTIONAL_HISTORY_EXAMPLE = {
    'vehicle_identity': {
        'make': 'Volkswagen',
        'model': 'Golf GTI',
        'first_registered': '14/03/2020',
        'previous_keepers': 2,
        'colour': 'White',
        'mot_due': '13/03/2027',
    },
    'kpis': {
        'mot_tests': 3,
        'latest_mot_mileage': '48,900 mi',
        'insurance_records': 1,
        'finance_records': 1,
    },
    'issues': [
        {
            'title': 'Odometer discrepancy detected',
            'detail': 'Mileage dropped from 51,200 mi (2025) to 48,900 mi (2026). Verify instrument cluster / MOT entry.',
            'severity': 'Review',
        },
        {
            'title': 'Insurance write-off record',
            'detail': 'Recorded non-structural damage (Cat N) on 20/09/2026.',
            'severity': 'Review',
        },
        {
            'title': 'Outstanding finance marker',
            'detail': '1 active finance agreement flagged — confirm settlement clearance with auction house.',
            'severity': 'Review',
        },
        {
            'title': 'Theft & exported clearance',
            'detail': 'No stolen or exported markers recorded.',
            'severity': 'Clear',
        },
        {
            'title': 'Category-adjusted valuation check',
            'detail': 'Baseline valuations reflect clean retail; apply 20–25% Cat N discount for conservative resale.',
            'severity': 'Review',
        },
    ],
    'mot_history': [
        {
            'test_date': '10/03/2026',
            'result': 'Pass',
            'odometer': '48,900 mi',
            'notes': 'Nearside front tyre worn close to legal limit.',
        },
        {
            'test_date': '12/03/2025',
            'result': 'Pass',
            'odometer': '51,200 mi',
            'notes': 'No advisories.',
        },
        {
            'test_date': '14/03/2024',
            'result': 'Fail',
            'odometer': '38,410 mi',
            'notes': 'Offside headlamp aim too low (rectified same day).',
        },
    ],
    'insurance_history': [
        {'date': '20/09/2026', 'description': 'Recorded non-structural damage', 'category': 'Cat N'}
    ],
    'valuations': {
        'Dealer forecourt': 19000,
        'Private average': 17300,
        'Trade average': 15200,
        'Auction': 14300,
        'Trade poor': 13700,
    },
}


def analyze_history_json(raw_data: dict) -> dict:
    """Normalize a Vehicle Data Global style JSON payload into a structured report."""
    if not raw_data:
        return FICTIONAL_HISTORY_EXAMPLE

    identity = raw_data.get('vehicle_identity') or FICTIONAL_HISTORY_EXAMPLE['vehicle_identity']
    mot = raw_data.get('mot_history') or FICTIONAL_HISTORY_EXAMPLE['mot_history']
    insurance = raw_data.get('insurance_history') or FICTIONAL_HISTORY_EXAMPLE['insurance_history']
    valuations = raw_data.get('valuations') or FICTIONAL_HISTORY_EXAMPLE['valuations']
    issues = raw_data.get('issues') or FICTIONAL_HISTORY_EXAMPLE['issues']
    kpis = raw_data.get('kpis') or {
        'mot_tests': len(mot),
        'latest_mot_mileage': mot[0].get('odometer', 'N/A') if mot else 'N/A',
        'insurance_records': len(insurance),
        'finance_records': raw_data.get('finance_records', 0),
    }

    return {
        'vehicle_identity': identity,
        'kpis': kpis,
        'issues': issues,
        'mot_history': mot,
        'insurance_history': insurance,
        'valuations': valuations,
    }
