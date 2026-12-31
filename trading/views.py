import csv
import json
from datetime import timedelta

from django.contrib import messages
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from trading.models import (
    BusinessVehicle,
    IntegrationConfig,
    SearchProfile,
    VehicleLot,
    WorkspaceSettings,
)
from trading.services.calculator import (
    calculate_deal_metrics,
    estimate_copart_uk_schedule_fee,
)
from trading.services.copart import (
    fetch_copart_public_lot,
    is_copart_car_payload,
    parse_csv_lots,
    sync_copart_public_cars,
)
from trading.services.history import FICTIONAL_HISTORY_EXAMPLE, analyze_history_json
from trading.services.seed import seed_demo_data


def _enrich_lots(lots):
    """Attach computed financial metrics & remaining time string to each car lot."""
    now = timezone.now()
    enriched = []
    for lot in lots:
        if not lot.is_car():
            continue
        metrics = lot.compute_metrics()
        delta = lot.auction_ends_at - now
        total_mins = max(0, int(delta.total_seconds() // 60))
        days, rem_mins = divmod(total_mins, 1440)
        hours, mins = divmod(rem_mins, 60)
        countdown = f"{days}d {hours}h {mins}m" if days > 0 else f"{hours}h {mins}m"
        enriched.append({'lot': lot, 'metrics': metrics, 'countdown': countdown, 'hours_left': total_mins / 60.0})
    return enriched


def demo_overview(request):
    all_cars = _enrich_lots(VehicleLot.objects.filter(is_demo=True))
    profiles = SearchProfile.objects.filter(is_active=True)

    matching = []
    for item in all_cars:
        if any(p.matches_lot(item['lot'], item['metrics']['profit_at_current_bid']) for p in profiles):
            matching.append(item)

    matching_sorted = sorted(matching, key=lambda x: x['metrics']['profit_at_current_bid'], reverse=True)
    upcoming = sorted(all_cars, key=lambda x: x['lot'].auction_ends_at)[:4]
    best_profit = matching_sorted[0]['metrics']['profit_at_current_bid'] if matching_sorted else 0
    realised_profit = sum(v.realised_profit for v in BusinessVehicle.objects.all())

    return render(
        request,
        'trading/overview.html',
        {
            'page_title': 'Trading overview',
            'breadcrumb': 'Demo overview',
            'mode_pill': 'Demo data',
            'total_inventory': len(all_cars),
            'matching_count': len(matching_sorted),
            'best_profit': best_profit,
            'realised_profit': realised_profit,
            'top_opportunities': matching_sorted[:6],
            'upcoming_auctions': upcoming,
            'profiles': SearchProfile.objects.all(),
        },
    )


def opportunity_radar(request):
    profile_id = request.GET.get('profile', 'all')
    source_filter = request.GET.get('source', 'demo')
    rank_by = request.GET.get('rank', 'profit')

    if source_filter == 'imported':
        qs = VehicleLot.objects.filter(is_demo=False)
    else:
        qs = VehicleLot.objects.filter(is_demo=True)

    all_cars = _enrich_lots(qs)
    profiles = SearchProfile.objects.all()

    if profile_id != 'all' and profile_id.isdigit():
        selected_profiles = profiles.filter(pk=int(profile_id))
    else:
        selected_profiles = profiles.filter(is_active=True)

    matches = []
    for item in all_cars:
        if not selected_profiles.exists() or any(
            p.matches_lot(item['lot'], item['metrics']['profit_at_current_bid']) for p in selected_profiles
        ):
            matches.append(item)

    if rank_by == 'ending':
        matches.sort(key=lambda x: x['lot'].auction_ends_at)
    else:
        matches.sort(key=lambda x: x['metrics']['profit_at_current_bid'], reverse=True)

    best_profit = max((m['metrics']['profit_at_current_bid'] for m in matches), default=0)
    copart_status = IntegrationConfig.objects.filter(key='copart_uk').first()
    vdg_status = IntegrationConfig.objects.filter(key='vdg').first()

    return render(
        request,
        'trading/radar.html',
        {
            'page_title': 'Opportunity radar',
            'breadcrumb': 'Opportunity radar',
            'mode_pill': 'Research only',
            'profiles': profiles,
            'selected_profile_id': profile_id,
            'source_filter': source_filter,
            'rank_by': rank_by,
            'total_inventory': len(all_cars),
            'matches': matches,
            'best_profit': best_profit,
            'copart_status': copart_status,
            'vdg_status': vdg_status,
            'last_scan': timezone.now().strftime('%H:%M:%S'),
        },
    )


def deal_desk(request):
    settings_obj = WorkspaceSettings.get_solo()

    if request.method == 'POST':
        action = request.POST.get('action', 'add_listing')
        if action == 'import_csv' and request.FILES.get('csv_file'):
            csv_text = request.FILES['csv_file'].read().decode('utf-8', errors='ignore')
            car_rows, skipped = parse_csv_lots(csv_text)
            created_count = 0
            for row in car_rows:
                _, created = VehicleLot.objects.update_or_create(
                    lot_ref=row['lot_ref'],
                    defaults={
                        **row,
                        'hidden_damage_reserve': settings_obj.min_risk_reserve,
                        'transport_cost': settings_obj.transport_cost,
                        'other_costs': settings_obj.other_costs,
                        'fee_rate': settings_obj.fee_rate,
                        'fixed_fees': settings_obj.fixed_fees,
                        'target_profit': settings_obj.min_profit_target,
                        'auction_ends_at': timezone.now() + timedelta(hours=20),
                        'is_demo': False,
                    },
                )
                if created:
                    created_count += 1
            messages.success(
                request,
                f"Imported {len(car_rows)} car lots ({created_count} new). Skipped {skipped} non-car rows.",
            )
            return redirect('desk')

        if action == 'add_listing':
            payload = {
                'vehicle_type': request.POST.get('vehicle_type', 'Cars'),
                'body_style': request.POST.get('body_style', 'Hatchback'),
                'title': f"{request.POST.get('year', '2020')} {request.POST.get('make', '')} {request.POST.get('model', '')} {request.POST.get('trim', '')}".strip(),
            }
            if not is_copart_car_payload(payload):
                messages.error(request, 'Only passenger cars are allowed. Vans and commercial vehicles are excluded.')
                return redirect('desk')

            current_bid = float(request.POST.get('current_bid') or 0)
            fee_mode = request.POST.get('fee_mode', 'Manual')
            tier = request.POST.get('copart_tier', 'B')
            bid_method = request.POST.get('copart_bid_method', 'Live')
            fixed_fees = (
                estimate_copart_uk_schedule_fee(current_bid, tier, bid_method)
                if fee_mode == 'Schedule'
                else settings_obj.fixed_fees
            )
            fee_rate = 0.0 if fee_mode == 'Schedule' else settings_obj.fee_rate

            lot_ref = (request.POST.get('lot_ref') or '').strip() or f"L{int(timezone.now().timestamp())}"
            VehicleLot.objects.update_or_create(
                lot_ref=lot_ref,
                defaults={
                    'source': request.POST.get('source', 'Copart UK'),
                    'source_url': request.POST.get('source_url', ''),
                    'vehicle_type': 'Cars',
                    'title': payload['title'],
                    'year': int(request.POST.get('year') or 2020),
                    'make': request.POST.get('make', 'Unknown'),
                    'model': request.POST.get('model', 'Car'),
                    'trim': request.POST.get('trim', ''),
                    'mileage': int(request.POST.get('mileage') or 0),
                    'category': request.POST.get('category', 'N'),
                    'primary_damage': request.POST.get('primary_damage', 'Front end'),
                    'fuel': request.POST.get('fuel', 'Petrol'),
                    'transmission': request.POST.get('transmission', 'Automatic'),
                    'body_style': request.POST.get('body_style', 'Hatchback'),
                    'auction_location': request.POST.get('auction_location', 'Newbury'),
                    'current_bid': current_bid,
                    'vat_applicable': request.POST.get('vat_applicable') == 'Yes',
                    'fee_mode': fee_mode,
                    'copart_tier': tier,
                    'copart_bid_method': bid_method,
                    'conservative_resale': float(request.POST.get('conservative_resale') or 11000),
                    'repair_total': float(request.POST.get('repair_total') or 1400),
                    'hidden_damage_reserve': float(request.POST.get('hidden_damage_reserve') or settings_obj.min_risk_reserve),
                    'transport_cost': float(request.POST.get('transport_cost') or settings_obj.transport_cost),
                    'other_costs': float(request.POST.get('other_costs') or settings_obj.other_costs),
                    'fee_rate': fee_rate,
                    'fixed_fees': fixed_fees,
                    'target_profit': settings_obj.min_profit_target,
                    'days_to_sale': int(request.POST.get('days_to_sale') or 21),
                    'vin': request.POST.get('vin', ''),
                    'registration': request.POST.get('registration', ''),
                    'notes': request.POST.get('notes', ''),
                    'auction_ends_at': timezone.now() + timedelta(hours=18),
                    'is_demo': False,
                },
            )
            messages.success(request, f"Saved car lot {lot_ref} to Deal Desk.")
            return redirect('desk')

    # Query & filter saved non-demo listings (or all if user chooses)
    q = (request.GET.get('q') or '').strip().lower()
    mode = request.GET.get('mode', 'all')
    sort_by = request.GET.get('sort', 'profit')
    profile_id = request.GET.get('profile', 'all')

    items = _enrich_lots(VehicleLot.objects.filter(is_demo=False))
    if q:
        items = [i for i in items if q in i['lot'].title.lower() or q in i['lot'].lot_ref.lower()]
    if mode == 'watchlist':
        items = [i for i in items if i['lot'].is_watchlisted]
    elif mode == 'next24':
        items = [i for i in items if i['hours_left'] <= 24]
    elif mode == 'rules':
        items = [i for i in items if i['metrics']['meets_rules']]

    if profile_id != 'all' and profile_id.isdigit():
        prof = SearchProfile.objects.filter(pk=int(profile_id)).first()
        if prof:
            items = [i for i in items if prof.matches_lot(i['lot'], i['metrics']['profit_at_current_bid'])]

    if sort_by == 'ending':
        items.sort(key=lambda x: x['lot'].auction_ends_at)
    elif sort_by == 'downside':
        items.sort(key=lambda x: x['metrics']['downside_profit'], reverse=True)
    elif sort_by == 'ppd':
        items.sort(key=lambda x: x['metrics']['profit_per_day'], reverse=True)
    else:
        items.sort(key=lambda x: x['metrics']['profit_at_current_bid'], reverse=True)

    meets_count = sum(1 for i in items if i['metrics']['meets_rules'])
    next24_count = sum(1 for i in items if i['hours_left'] <= 24)

    return render(
        request,
        'trading/desk.html',
        {
            'page_title': 'Deal desk',
            'breadcrumb': 'Deal desk',
            'mode_pill': 'Research only',
            'items': items,
            'research_count': len(items),
            'meets_count': meets_count,
            'next24_count': next24_count,
            'profiles': SearchProfile.objects.all(),
            'q': q,
            'mode': mode,
            'sort_by': sort_by,
            'profile_id': profile_id,
            'settings_obj': settings_obj,
        },
    )


def vehicle_history(request):
    report = None
    raw_json = ''
    selected_lot_ref = request.GET.get('lot', '')

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'run_example':
            raw_json = json.dumps(FICTIONAL_HISTORY_EXAMPLE, indent=2)
            report = analyze_history_json(FICTIONAL_HISTORY_EXAMPLE)
        elif action == 'analyze_json':
            raw_json = request.POST.get('raw_json', '').strip()
            try:
                parsed = json.loads(raw_json) if raw_json else {}
                report = analyze_history_json(parsed)
            except json.JSONDecodeError:
                messages.error(request, 'Invalid JSON payload. Showing fictional example structure instead.')
                report = analyze_history_json(FICTIONAL_HISTORY_EXAMPLE)

    lots = VehicleLot.objects.all()[:20]
    return render(
        request,
        'trading/history.html',
        {
            'page_title': 'Vehicle history',
            'breadcrumb': 'Vehicle history',
            'mode_pill': 'Research only',
            'report': report,
            'raw_json': raw_json,
            'lots': lots,
            'selected_lot_ref': selected_lot_ref,
        },
    )


def car_finder(request):
    q = (request.GET.get('q') or '').strip().lower()
    category = request.GET.get('category', 'all')
    profile_id = request.GET.get('profile', 'all')
    sort_by = request.GET.get('sort', 'profit')

    items = _enrich_lots(VehicleLot.objects.all())
    if q:
        items = [
            i for i in items
            if q in i['lot'].title.lower() or q in i['lot'].lot_ref.lower() or q in i['lot'].auction_location.lower()
        ]
    if category != 'all':
        items = [i for i in items if i['lot'].category.lower() == category.lower()]
    if profile_id == 'active':
        profs = SearchProfile.objects.filter(is_active=True)
        items = [i for i in items if any(p.matches_lot(i['lot'], i['metrics']['profit_at_current_bid']) for p in profs)]
    elif profile_id.isdigit():
        prof = SearchProfile.objects.filter(pk=int(profile_id)).first()
        if prof:
            items = [i for i in items if prof.matches_lot(i['lot'], i['metrics']['profit_at_current_bid'])]

    if sort_by == 'ending':
        items.sort(key=lambda x: x['lot'].auction_ends_at)
    elif sort_by == 'lowest_bid':
        items.sort(key=lambda x: x['lot'].current_bid)
    elif sort_by == 'newest':
        items.sort(key=lambda x: x['lot'].year, reverse=True)
    else:
        items.sort(key=lambda x: x['metrics']['profit_at_current_bid'], reverse=True)

    return render(
        request,
        'trading/finder.html',
        {
            'page_title': 'Car Finder',
            'breadcrumb': 'Demo finder',
            'mode_pill': 'Demo data',
            'items': items,
            'profiles': SearchProfile.objects.all(),
            'q': q,
            'category': category,
            'profile_id': profile_id,
            'sort_by': sort_by,
        },
    )


def search_profiles(request):
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'save':
            pid = request.POST.get('profile_id')
            defaults = {
                'name': request.POST.get('name', 'New Car Profile'),
                'make': request.POST.get('make') or 'Any',
                'model': request.POST.get('model') or 'Any',
                'year_from': int(request.POST.get('year_from') or 2015),
                'year_to': int(request.POST.get('year_to') or 2026),
                'max_hammer_bid': float(request.POST['max_hammer_bid']) if request.POST.get('max_hammer_bid') else None,
                'max_mileage': int(request.POST.get('max_mileage') or 95000),
                'min_profit_target': float(request.POST.get('min_profit_target') or 1500),
                'fuel': request.POST.get('fuel') or 'Any',
                'transmission': request.POST.get('transmission') or 'Any',
                'accepted_categories': request.POST.getlist('categories'),
                'accepted_damage': request.POST.getlist('damage'),
                'is_active': request.POST.get('is_active') == 'on',
            }
            if pid and pid.isdigit():
                SearchProfile.objects.filter(pk=int(pid)).update(**defaults)
                messages.success(request, 'Search profile updated.')
            else:
                SearchProfile.objects.create(**defaults)
                messages.success(request, 'New search profile created.')
        elif action == 'toggle' and request.POST.get('profile_id', '').isdigit():
            prof = get_object_or_404(SearchProfile, pk=int(request.POST['profile_id']))
            prof.is_active = not prof.is_active
            prof.save()
        elif action == 'delete' and request.POST.get('profile_id', '').isdigit():
            SearchProfile.objects.filter(pk=int(request.POST['profile_id'])).delete()
            messages.success(request, 'Search profile deleted.')
        return redirect('profiles')

    all_cars = _enrich_lots(VehicleLot.objects.all())
    profile_rows = []
    for p in SearchProfile.objects.all():
        match_count = sum(1 for c in all_cars if p.matches_lot(c['lot'], c['metrics']['profit_at_current_bid']))
        profile_rows.append({'profile': p, 'match_count': match_count})

    return render(
        request,
        'trading/profiles.html',
        {
            'page_title': 'Search Profiles',
            'breadcrumb': 'Search Profiles',
            'mode_pill': 'Demo data',
            'profile_rows': profile_rows,
            'all_categories': ['N', 'S', 'Unrecorded', 'X'],
            'all_damages': ['Front end', 'Rear end', 'Side damage', 'Minor dents', 'Mechanical', 'Vandalism', 'Flood', 'Fire'],
        },
    )


def vehicle_investigator(request):
    lookup = (request.GET.get('lookup') or '').strip()
    items = _enrich_lots(VehicleLot.objects.all())
    matched_lot = None
    if lookup:
        for i in items:
            if lookup.lower() in i['lot'].lot_ref.lower() or lookup.lower() in (i['lot'].source_url or '').lower():
                matched_lot = i['lot'].lot_ref
                break
    return render(
        request,
        'trading/reports.html',
        {
            'page_title': 'Vehicle Investigator',
            'breadcrumb': 'Demo reports',
            'mode_pill': 'Demo data',
            'items': items,
            'lookup': lookup,
            'matched_lot': matched_lot,
        },
    )


def watchlist_view(request):
    items = _enrich_lots(VehicleLot.objects.filter(is_watchlisted=True))
    return render(
        request,
        'trading/watchlist.html',
        {
            'page_title': 'Watchlist',
            'breadcrumb': 'Demo watchlist',
            'mode_pill': 'Demo data',
            'items': items,
        },
    )


def bid_calculator(request):
    settings_obj = WorkspaceSettings.get_solo()
    selected_ref = request.GET.get('lot', 'manual')
    selected_lot = VehicleLot.objects.filter(lot_ref=selected_ref).first() if selected_ref != 'manual' else None

    if request.method == 'POST':
        action = request.POST.get('action')
        lot_ref = request.POST.get('selected_lot_ref', 'manual')
        if action == 'save_lot' and lot_ref != 'manual':
            lot = get_object_or_404(VehicleLot, lot_ref=lot_ref)
            lot.conservative_resale = float(request.POST.get('resale') or lot.conservative_resale)
            lot.current_bid = float(request.POST.get('current_bid') or lot.current_bid)
            lot.repair_total = float(request.POST.get('repair_total') or lot.repair_total)
            lot.hidden_damage_reserve = float(request.POST.get('hidden_reserve') or lot.hidden_damage_reserve)
            lot.transport_cost = float(request.POST.get('transport') or lot.transport_cost)
            lot.other_costs = float(request.POST.get('other_costs') or lot.other_costs)
            lot.fee_rate = float(request.POST.get('fee_rate') or lot.fee_rate)
            lot.fixed_fees = float(request.POST.get('fixed_fees') or lot.fixed_fees)
            lot.target_profit = float(request.POST.get('target_profit') or lot.target_profit)
            lot.save()
            messages.success(request, f"Saved calculator assumptions for {lot.lot_ref}.")
            return redirect(f"/calculator/?lot={lot.lot_ref}")

    if selected_lot:
        inputs = {
            'resale': selected_lot.conservative_resale,
            'current_bid': selected_lot.current_bid,
            'repair_total': selected_lot.repair_total,
            'hidden_reserve': selected_lot.hidden_damage_reserve,
            'transport': selected_lot.transport_cost,
            'other_costs': selected_lot.other_costs,
            'fee_rate': selected_lot.fee_rate,
            'fixed_fees': selected_lot.fixed_fees,
            'target_profit': selected_lot.target_profit,
        }
    else:
        inputs = {
            'resale': 12500,
            'current_bid': 4500,
            'repair_total': 1475,
            'hidden_reserve': 1000,
            'transport': settings_obj.transport_cost,
            'other_costs': 425,
            'fee_rate': settings_obj.fee_rate,
            'fixed_fees': settings_obj.fixed_fees,
            'target_profit': 2500,
        }

    metrics = calculate_deal_metrics(**inputs)
    lots = VehicleLot.objects.all()
    return render(
        request,
        'trading/calculator.html',
        {
            'page_title': 'Maximum Bid Calculator',
            'breadcrumb': 'Bid Calculator',
            'mode_pill': 'Demo data',
            'lots': lots,
            'selected_ref': selected_ref,
            'inputs': inputs,
            'metrics': metrics,
        },
    )


def my_business(request):
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'add_vehicle':
            BusinessVehicle.objects.create(
                vehicle_name=request.POST.get('vehicle_name', 'Untitled Car'),
                purchase_date=request.POST.get('purchase_date') or timezone.now().date(),
                purchase_price=float(request.POST.get('purchase_price') or 0),
                auction_fees=float(request.POST.get('auction_fees') or 0),
                repair_expenses=float(request.POST.get('repair_expenses') or 0),
                other_expenses=float(request.POST.get('other_expenses') or 0),
                sale_proceeds=float(request.POST.get('sale_proceeds') or 0),
                notes=request.POST.get('notes', ''),
            )
            messages.success(request, 'Vehicle added to My Business ledger.')
        elif action == 'delete_vehicle' and request.POST.get('id', '').isdigit():
            BusinessVehicle.objects.filter(pk=int(request.POST['id'])).delete()
            messages.success(request, 'Vehicle removed from ledger.')
        return redirect('business')

    vehicles = BusinessVehicle.objects.all().order_by('-purchase_date', '-id')
    in_stock = [v for v in vehicles if not v.is_sold]
    sold = [v for v in vehicles if v.is_sold]
    return render(
        request,
        'trading/business.html',
        {
            'page_title': 'My Business',
            'breadcrumb': 'My Business',
            'mode_pill': 'Research only',
            'vehicles': vehicles,
            'in_stock_count': len(in_stock),
            'stock_invested': sum(v.total_invested for v in in_stock),
            'sold_count': len(sold),
            'realised_profit': sum(v.realised_profit for v in sold),
        },
    )


def export_business_csv(request):
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="my_business_ledger.csv"'
    writer = csv.writer(response)
    writer.writerow([
        'Vehicle', 'Purchase Date', 'Purchase Price (£)', 'Auction Fees (£)',
        'Repair Expenses (£)', 'Other Expenses (£)', 'Total Invested (£)',
        'Sale Proceeds (£)', 'Realised Profit (£)', 'Notes',
    ])
    for v in BusinessVehicle.objects.all().order_by('-purchase_date'):
        writer.writerow([
            v.vehicle_name, v.purchase_date, v.purchase_price, v.auction_fees,
            v.repair_expenses, v.other_expenses, v.total_invested,
            v.sale_proceeds, v.realised_profit, v.notes,
        ])
    return response


def integrations_settings(request):
    settings_obj = WorkspaceSettings.get_solo()

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'save_settings':
            settings_obj.fee_rate = float(request.POST.get('fee_rate') or 12)
            settings_obj.fixed_fees = float(request.POST.get('fixed_fees') or 180)
            settings_obj.transport_cost = float(request.POST.get('transport_cost') or 250)
            settings_obj.other_costs = float(request.POST.get('other_costs') or 350)
            settings_obj.min_risk_reserve = float(request.POST.get('min_risk_reserve') or 750)
            settings_obj.min_profit_target = float(request.POST.get('min_profit_target') or 2000)
            settings_obj.save()
            messages.success(request, 'Default deal assumptions saved.')
        elif action == 'save_integration_note':
            cfg = get_object_or_404(IntegrationConfig, key=request.POST.get('key'))
            cfg.notes = request.POST.get('notes', '')
            cfg.save()
            messages.success(request, f'Saved integration notes for {cfg.name}.')
        elif action == 'reset_demo':
            seed_demo_data(reset=True)
            messages.success(request, 'Demo car data and defaults reset.')
        return redirect('settings')

    integrations = IntegrationConfig.objects.all()
    return render(
        request,
        'trading/settings.html',
        {
            'page_title': 'Integrations & Settings',
            'breadcrumb': 'Integrations & Settings',
            'mode_pill': 'Research only',
            'settings_obj': settings_obj,
            'integrations': integrations,
        },
    )


def export_backup_json(request):
    data = {
        'settings': {
            'fee_rate': WorkspaceSettings.get_solo().fee_rate,
            'fixed_fees': WorkspaceSettings.get_solo().fixed_fees,
            'transport_cost': WorkspaceSettings.get_solo().transport_cost,
            'other_costs': WorkspaceSettings.get_solo().other_costs,
            'min_risk_reserve': WorkspaceSettings.get_solo().min_risk_reserve,
            'min_profit_target': WorkspaceSettings.get_solo().min_profit_target,
        },
        'lots_count': VehicleLot.objects.count(),
        'profiles_count': SearchProfile.objects.count(),
        'business_count': BusinessVehicle.objects.count(),
    }
    response = HttpResponse(json.dumps(data, indent=2), content_type='application/json')
    response['Content-Disposition'] = 'attachment; filename="ai_motor_trader_backup.json"'
    return response


def lot_detail_api(request, lot_ref):
    lot = get_object_or_404(VehicleLot, lot_ref=lot_ref)
    metrics = lot.compute_metrics()
    return JsonResponse({
        'lot_ref': lot.lot_ref,
        'title': lot.title,
        'source': lot.source,
        'source_url': lot.source_url,
        'year': lot.year,
        'make': lot.make,
        'model': lot.model,
        'mileage': lot.mileage,
        'category': lot.category,
        'primary_damage': lot.primary_damage,
        'fuel': lot.fuel,
        'transmission': lot.transmission,
        'auction_location': lot.auction_location,
        'keys_available': lot.keys_available,
        'running_condition': lot.running_condition,
        'vin': lot.vin or 'Masked (member login)',
        'registration': lot.registration or 'Masked',
        'current_bid': lot.current_bid,
        'conservative_resale': lot.conservative_resale,
        'repair_total': lot.repair_total,
        'hidden_damage_reserve': lot.hidden_damage_reserve,
        'transport_cost': lot.transport_cost,
        'other_costs': lot.other_costs,
        'fee_rate': lot.fee_rate,
        'fixed_fees': lot.fixed_fees,
        'target_profit': lot.target_profit,
        'is_watchlisted': lot.is_watchlisted,
        'parts_breakdown': lot.parts_breakdown,
        'comparables': lot.comparables,
        'history_checks': lot.history_checks,
        'images': lot.images,
        'metrics': metrics,
    })


@require_POST
def toggle_watchlist(request, lot_ref):
    lot = get_object_or_404(VehicleLot, lot_ref=lot_ref)
    lot.is_watchlisted = not lot.is_watchlisted
    lot.save(update_fields=['is_watchlisted'])
    return JsonResponse({
        'lot_ref': lot.lot_ref,
        'is_watchlisted': lot.is_watchlisted,
        'watchlist_count': VehicleLot.objects.filter(is_watchlisted=True).count(),
    })


@require_POST
def add_lot_to_business(request, lot_ref):
    lot = get_object_or_404(VehicleLot, lot_ref=lot_ref)
    metrics = lot.compute_metrics()
    BusinessVehicle.objects.create(
        vehicle_name=lot.title,
        purchase_date=timezone.now().date(),
        purchase_price=lot.current_bid,
        auction_fees=metrics['estimated_auction_fees'],
        repair_expenses=lot.repair_total,
        other_expenses=lot.transport_cost + lot.other_costs,
        sale_proceeds=0,
        notes=f"Added from {lot.lot_ref} ({lot.source})",
    )
    return JsonResponse({'ok': True, 'message': f"Added {lot.title} to My Business."})


@require_POST
def copart_preview_api(request):
    try:
        body = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        body = {}
    url = body.get('url', '').strip()
    if not url:
        return JsonResponse({'error': 'Please provide a Copart UK lot URL.'}, status=400)
    data = fetch_copart_public_lot(url)
    if not is_copart_car_payload(data):
        return JsonResponse({'error': 'Excluded: Only passenger cars are supported (vans/commercials rejected).'}, status=400)
    data['auction_ends_at'] = data['auction_ends_at'].isoformat()
    return JsonResponse(data)


@require_POST
def sync_copart_radar(request):
    settings_obj = WorkspaceSettings.get_solo()
    make_query = (request.POST.get('make') or '').strip()
    try:
        limit = int(request.POST.get('limit') or 50)
    except ValueError:
        limit = 50
    result = sync_copart_public_cars(make=make_query, limit=limit)
    if result['ok'] and result['lots']:
        synced_refs = [row['lot_ref'] for row in result['lots']]
        new_count = 0
        updated_count = 0
        with transaction.atomic():
            for row in result['lots']:
                est_retail = row.get('estimated_retail_value') or 11000.0
                conservative_resale = round(est_retail * 0.72, -1) if est_retail > 0 else 9500.0
                _, created = VehicleLot.objects.update_or_create(
                    lot_ref=row['lot_ref'],
                    defaults={
                        **row,
                        'conservative_resale': conservative_resale,
                        'repair_total': 1400.0,
                        'hidden_damage_reserve': settings_obj.min_risk_reserve,
                        'transport_cost': settings_obj.transport_cost,
                        'other_costs': settings_obj.other_costs,
                        'fee_rate': settings_obj.fee_rate,
                        'fixed_fees': settings_obj.fixed_fees,
                        'target_profit': settings_obj.min_profit_target,
                        'auction_ends_at': timezone.now() + timedelta(hours=18),
                        'is_demo': False,
                    },
                )
                if created:
                    new_count += 1
                else:
                    updated_count += 1

            stale_qs = VehicleLot.objects.filter(source='Copart UK', is_demo=False).exclude(
                lot_ref__in=synced_refs
            )
            if make_query and make_query.lower() != 'any':
                stale_qs = stale_qs.filter(make__iexact=make_query)
            removed_count, _ = stale_qs.delete()

        messages.success(
            request,
            f"Synced {len(synced_refs)} live Copart UK cars "
            f"({new_count} new, {updated_count} updated, {removed_count} sold/removed deleted).",
        )
    elif result['ok']:
        messages.info(request, 'No matching Copart UK cars returned for this query.')
    else:
        messages.warning(request, result['message'])
    return redirect('/radar/?source=imported')
