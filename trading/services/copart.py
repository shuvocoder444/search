"""Copart UK (Cars-Only) lot URL parser, public metadata fetcher, and CSV/JSON importer."""

import csv
import io
import re
from datetime import timedelta
from urllib.parse import urlparse

import requests
from django.utils import timezone

EXCLUDED_VEHICLE_TYPES = (
    'commercial',
    'van',
    'motorcycle',
    'hgv',
    'plant',
    'caravan',
    'agricultural',
    'recreational',
)


def extract_copart_lot_id(url_or_ref: str) -> str:
    """Extract numeric Copart lot ID from a URL or raw lot reference."""
    text = (url_or_ref or '').strip()
    match = re.search(r'/lot/(\d+)', text)
    if match:
        return match.group(1)
    digits = re.sub(r'\D', '', text)
    return digits or text


def is_copart_car_payload(payload: dict) -> bool:
    """Enforce Cars-only rule: reject vans, commercials, motorcycles, HGV, plant."""
    vtype = str(payload.get('vehicle_type', 'Cars')).lower()
    body = str(payload.get('body_style', '')).lower()
    title = str(payload.get('title', '')).lower()
    if any(word in vtype for word in EXCLUDED_VEHICLE_TYPES):
        return False
    if any(word in body for word in ('panel van', 'box van', 'tipper', 'dropside', 'luton')):
        return False
    if 'boxer' in title and 'van' in title:
        return False
    return True


def fetch_copart_public_lot(lot_url: str) -> dict:
    """
    Fetch publicly visible metadata from a Copart UK lot URL.
    Falls back cleanly with parsed URL slug info if Copart blocks server-side requests.
    """
    parsed = urlparse(lot_url.strip())
    lot_id = extract_copart_lot_id(lot_url)
    slug_parts = [p for p in parsed.path.split('/') if p]
    slug = slug_parts[-1] if len(slug_parts) >= 3 else ''

    # Parse year/make/model from URL slug as reliable baseline
    tokens = slug.replace('clean-title-', '').split('-')
    year = 2020
    make = 'Unknown'
    model = 'Car'
    for idx, tok in enumerate(tokens):
        if tok.isdigit() and len(tok) == 4 and 1990 <= int(tok) <= 2027:
            year = int(tok)
            if idx + 1 < len(tokens):
                make = tokens[idx + 1].title()
            if idx + 2 < len(tokens):
                model = tokens[idx + 2].title()
            break

    result = {
        'lot_ref': f'CP-{lot_id}' if lot_id else 'CP-NEW',
        'source': 'Copart UK',
        'source_url': lot_url.strip(),
        'vehicle_type': 'Cars',
        'title': f'{year} {make} {model}'.strip(),
        'year': year,
        'make': make,
        'model': model,
        'auction_ends_at': timezone.now() + timedelta(hours=18),
        'fetched_live': False,
    }

    try:
        resp = requests.get(
            lot_url.strip(),
            timeout=8,
            headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0'},
        )
        if resp.status_code == 200 and '<title>' in resp.text:
            html = resp.text
            title_match = re.search(r'<title>(.*?)</title>', html, re.S | re.I)
            if title_match:
                clean_title = re.sub(r'\s*\|.*$', '', title_match.group(1)).strip()
                if clean_title and 'copart' not in clean_title.lower():
                    result['title'] = clean_title[:180]
            # Extract HD image URLs if embedded
            imgs = re.findall(r'https://cs\.copart\.com/[^"\'\s]+_hrs\.jpg', html)
            if imgs:
                result['images'] = list(dict.fromkeys(imgs))[:10]
            if 'VAT to be added' in html or '+20% VAT' in html:
                result['vat_applicable'] = True
            result['fetched_live'] = True
    except requests.RequestException:
        pass

    return result


def parse_csv_lots(csv_text: str) -> tuple[list[dict], int]:
    """
    Parse uploaded CSV text into car lot dicts.
    Returns (valid_car_rows, skipped_non_car_count).
    """
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    cars = []
    skipped = 0
    for row in reader:
        norm = {k.strip().lower().replace(' ', '_'): (v or '').strip() for k, v in row.items() if k}
        payload = {
            'lot_ref': norm.get('lot_ref') or norm.get('lot_number') or norm.get('lot') or '',
            'source': norm.get('source') or 'Copart UK',
            'source_url': norm.get('source_url') or norm.get('url') or '',
            'vehicle_type': norm.get('vehicle_type') or 'Cars',
            'title': norm.get('title') or f"{norm.get('year', '2020')} {norm.get('make', '')} {norm.get('model', '')}".strip(),
            'year': int(norm.get('year') or 2020),
            'make': norm.get('make') or 'Unknown',
            'model': norm.get('model') or 'Model',
            'mileage': int(float(norm.get('mileage') or norm.get('odometer') or 0)),
            'category': norm.get('category') or 'N',
            'primary_damage': norm.get('primary_damage') or norm.get('damage') or 'Front end',
            'fuel': norm.get('fuel') or 'Petrol',
            'transmission': norm.get('transmission') or 'Automatic',
            'body_style': norm.get('body_style') or 'Hatchback',
            'auction_location': norm.get('location') or norm.get('yard') or 'Newbury',
            'current_bid': float(norm.get('current_bid') or norm.get('bid') or 0),
            'conservative_resale': float(norm.get('resale') or norm.get('conservative_resale') or 11000),
            'repair_total': float(norm.get('repair_total') or 1400),
            'vat_applicable': str(norm.get('vat') or '').lower() in ('yes', 'true', '1'),
        }
        if not payload['lot_ref']:
            continue
        if not is_copart_car_payload(payload):
            skipped += 1
            continue
        cars.append(payload)
    return cars, skipped


def sync_copart_public_cars(make: str = '', limit: int = 20) -> dict:
    """
    Attempt to fetch public Cars-only (VEHTYPE_V) lots from Copart UK's public search endpoint.
    Supports up to 200 lots via page size / pagination.
    """
    session = requests.Session()
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36',
        'Accept': 'application/json, text/plain, */*',
        'Content-Type': 'application/json',
        'Origin': 'https://www.copart.co.uk',
        'Referer': 'https://www.copart.co.uk/lotSearchResults/',
    }
    query_str = make.strip() if make and make.lower() != 'any' else '*'
    target_limit = min(2000, max(1, int(limit)))
    page_size = min(100, target_limit)
    payload = {
        'query': [query_str],
        'filter': {'VEHT': ['vehicle_type_code:VEHTYPE_V']},
        'sort': ['auction_date_type desc', 'auction_date_utc asc'],
        'page': 0,
        'size': page_size,
        'start': 0,
        'watchListOnly': False,
        'freeFormSearch': True,
        'hideImages': False,
        'defaultSort': False,
        'specificRowProvided': False,
        'displayName': '',
        'searchName': '',
        'backUrl': '',
        'includeTagByField': {},
        'rawParams': {},
    }

    try:
        # Warm session cookies on public search page first
        session.get('https://www.copart.co.uk/lotSearchResults/', headers=headers, timeout=10)
        content = []
        pages_needed = (target_limit + page_size - 1) // page_size
        for page_idx in range(pages_needed):
            payload['page'] = page_idx
            payload['start'] = page_idx * page_size
            resp = session.post(
                'https://www.copart.co.uk/public/lots/search-results',
                json=payload,
                headers=headers,
                timeout=15,
            )
            if resp.status_code != 200:
                if not content:
                    return {
                        'ok': False,
                        'imported': 0,
                        'skipped': 0,
                        'lots': [],
                        'message': f"Copart UK returned HTTP {resp.status_code}. Please use Deal Desk Lot URL or CSV import, or connect an authorised feed.",
                    }
                break
            data = resp.json()
            batch = data.get('data', {}).get('results', {}).get('content', [])
            if not batch:
                break
            content.extend(batch)
            if len(content) >= target_limit:
                content = content[:target_limit]
                break
        lots = []
        skipped = 0
        for row in content:
            lot_num = str(row.get('ln') or row.get('lotNumberStr') or '').strip()
            if not lot_num:
                continue
            try:
                year = int(float(row.get('lcy') or 2020))
            except (TypeError, ValueError):
                year = 2020
            mk = str(row.get('mkn') or 'Unknown').strip().title()
            md = str(row.get('md') or row.get('ld') or 'Car').strip()
            title = str(row.get('ld') or f"{year} {mk} {md}").strip()
            raw_cat = row.get('sc') if isinstance(row.get('sc'), str) else (
                row.get('rc') if isinstance(row.get('rc'), str) else 'N'
            )
            category = str(raw_cat).replace('Category ', '').strip()[:30] or 'N'
            try:
                mileage = int(float(row.get('orr') or 0))
            except (TypeError, ValueError):
                mileage = 0
            try:
                current_bid = float(row.get('hb') or 0)
            except (TypeError, ValueError):
                current_bid = 0.0
            try:
                est_retail = float(row.get('la') or 0)
            except (TypeError, ValueError):
                est_retail = 0.0

            lot_dict = {
                'lot_ref': f"CP-{lot_num}",
                'source': 'Copart UK',
                'source_url': f"https://www.copart.co.uk/lot/{lot_num}",
                'vehicle_type': 'Cars',
                'title': title[:190],
                'year': year,
                'make': mk[:75],
                'model': md[:75],
                'mileage': mileage,
                'category': category,
                'primary_damage': str(row.get('dd') or 'Front end').strip()[:75],
                'fuel': str(row.get('ft') or 'Petrol').strip()[:35],
                'transmission': str(row.get('tmtp') or 'Automatic').strip()[:55],
                'body_style': str(row.get('bstl') or 'Hatchback').strip()[:55],
                'auction_location': str(row.get('yn') or 'UK Yard').strip().title()[:95],
                'current_bid': current_bid,
                'estimated_retail_value': est_retail,
                'vat_applicable': bool(row.get('vat')),
                'images': [str(row['tims'])] if row.get('tims') else [],
            }
            if not is_copart_car_payload(lot_dict):
                skipped += 1
                continue
            lots.append(lot_dict)

        return {
            'ok': True,
            'imported': len(lots),
            'skipped': skipped,
            'lots': lots,
            'message': f"Synced {len(lots)} live Copart UK cars (skipped {skipped} non-cars).",
        }
    except Exception as exc:
        return {
            'ok': False,
            'imported': 0,
            'skipped': 0,
            'lots': [],
            'message': f"Could not reach Copart UK live search ({exc}). Use Deal Desk Lot URL or CSV import.",
        }
