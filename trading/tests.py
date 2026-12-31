from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from trading.models import VehicleLot
from trading.services.calculator import calculate_deal_metrics
from trading.services.copart import is_copart_car_payload, parse_csv_lots
from trading.services.seed import seed_demo_data


class FinancialCalculatorTests(TestCase):
    def test_d1001_verified_formulas(self):
        m = calculate_deal_metrics(
            resale=12500,
            current_bid=4200,
            repair_total=1450,
            hidden_reserve=750,
            transport=250,
            other_costs=350,
            fee_rate=12.0,
            fixed_fees=180,
            target_profit=2000,
        )
        self.assertEqual(m['estimated_auction_fees'], 684.0)
        self.assertEqual(m['total_cost'], 7684.0)
        self.assertEqual(m['profit_at_current_bid'], 4816.0)
        self.assertEqual(m['return_on_cost_pct'], 62.7)
        self.assertEqual(m['recommended_max_bid'], 6710.0)
        self.assertEqual(m['downside_profit'], 3204.0)
        self.assertTrue(m['meets_rules'])


class CopartCarsOnlyTests(TestCase):
    def test_rejects_vans_and_commercials(self):
        self.assertFalse(is_copart_car_payload({'vehicle_type': 'Commercial Under 7.5 Tonnes', 'body_style': 'Panel Van'}))
        self.assertFalse(is_copart_car_payload({'vehicle_type': 'Motorcycle'}))
        self.assertTrue(is_copart_car_payload({'vehicle_type': 'Cars', 'body_style': 'Hatchback'}))

    def test_csv_importer_skips_non_cars(self):
        csv_data = (
            "lot_ref,vehicle_type,title,year,make,model,mileage,category,current_bid,resale\n"
            "CP-101,Cars,2020 Ford Focus,2020,Ford,Focus,30000,N,3000,9500\n"
            "CP-102,Commercial Under 7.5 Tonnes,2019 Peugeot Boxer Van,2019,Peugeot,Boxer,80000,S,1500,8000\n"
        )
        cars, skipped = parse_csv_lots(csv_data)
        self.assertEqual(len(cars), 1)
        self.assertEqual(cars[0]['lot_ref'], 'CP-101')
        self.assertEqual(skipped, 1)


class WorkspaceViewsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed_demo_data(reset=True)

    def test_all_11_screens_load_200(self):
        routes = [
            'overview', 'radar', 'desk', 'history', 'finder',
            'profiles', 'reports', 'watchlist', 'calculator', 'business', 'settings',
        ]
        for name in routes:
            resp = self.client.get(reverse(name))
            self.assertEqual(resp.status_code, 200, f"Route {name} failed")

    def test_lot_detail_and_watchlist_toggle_api(self):
        resp = self.client.get(reverse('lot_detail_api', args=['D1001']))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['lot_ref'], 'D1001')

        lot = VehicleLot.objects.get(lot_ref='D1003')
        self.assertFalse(lot.is_watchlisted)
        toggle = self.client.post(reverse('toggle_watchlist', args=['D1003']))
        self.assertEqual(toggle.status_code, 200)
        self.assertTrue(toggle.json()['is_watchlisted'])

    @patch('trading.views.sync_copart_public_cars')
    def test_sync_copart_removes_sold_or_missing_cars(self, mock_sync):
        # Seed an old Copart car that is no longer on Copart UK
        VehicleLot.objects.create(
            lot_ref='CP-OLD1', source='Copart UK', vehicle_type='Cars',
            title='2018 Ford Fiesta', year=2018, make='Ford', model='Fiesta',
            is_demo=False,
        )
        mock_sync.return_value = {
            'ok': True, 'imported': 1, 'skipped': 0, 'message': 'ok',
            'lots': [{
                'lot_ref': 'CP-NEW1', 'source': 'Copart UK', 'source_url': 'https://www.copart.co.uk/lot/999',
                'vehicle_type': 'Cars', 'title': '2021 BMW 1 Series', 'year': 2021, 'make': 'BMW',
                'model': '1 Series', 'mileage': 25000, 'category': 'N', 'primary_damage': 'Front end',
                'fuel': 'Petrol', 'transmission': 'Automatic', 'body_style': 'Hatchback',
                'auction_location': 'Newbury', 'current_bid': 4500.0, 'estimated_retail_value': 12000.0,
                'vat_applicable': False, 'images': [],
            }],
        }
        resp = self.client.post(reverse('sync_copart_radar'), {'make': '', 'limit': '50'})
        self.assertEqual(resp.status_code, 302)
        self.assertFalse(VehicleLot.objects.filter(lot_ref='CP-OLD1').exists())
        self.assertTrue(VehicleLot.objects.filter(lot_ref='CP-NEW1').exists())
        # Demo lots remain untouched
        self.assertTrue(VehicleLot.objects.filter(lot_ref='D1001').exists())
