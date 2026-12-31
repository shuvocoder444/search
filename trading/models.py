from django.db import models
from django.utils import timezone


class WorkspaceSettings(models.Model):
    """Global default deal assumptions for the trading workspace."""

    fee_rate = models.FloatField(default=12.0)
    fixed_fees = models.FloatField(default=180.0)
    transport_cost = models.FloatField(default=250.0)
    other_costs = models.FloatField(default=350.0)
    min_risk_reserve = models.FloatField(default=750.0)
    min_profit_target = models.FloatField(default=2000.0)
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def get_solo(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self):
        return f"Workspace Settings (Fee {self.fee_rate}%, Target £{self.min_profit_target:.0f})"


class SearchProfile(models.Model):
    """Saved buying criteria for filtering and ranking car opportunities."""

    name = models.CharField(max_length=120)
    make = models.CharField(max_length=80, default='Any', blank=True)
    model = models.CharField(max_length=80, default='Any', blank=True)
    year_from = models.PositiveIntegerField(default=2015)
    year_to = models.PositiveIntegerField(default=2026)
    max_hammer_bid = models.FloatField(null=True, blank=True)
    max_mileage = models.PositiveIntegerField(default=95000)
    min_profit_target = models.FloatField(default=1500.0)
    fuel = models.CharField(max_length=50, default='Any', blank=True)
    transmission = models.CharField(max_length=50, default='Any', blank=True)
    accepted_categories = models.JSONField(default=list, blank=True)
    accepted_damage = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def matches_lot(self, lot, profit_at_current_bid: float) -> bool:
        """Check whether a car lot satisfies this profile's criteria."""
        if not lot.is_car():
            return False
        if self.make and self.make.lower() != 'any' and self.make.lower() not in lot.make.lower():
            return False
        if self.model and self.model.lower() != 'any' and self.model.lower() not in lot.model.lower():
            return False
        if lot.year and (lot.year < self.year_from or lot.year > self.year_to):
            return False
        if self.max_mileage and lot.mileage and lot.mileage > self.max_mileage:
            return False
        if self.max_hammer_bid is not None and lot.current_bid > self.max_hammer_bid:
            return False
        if profit_at_current_bid < self.min_profit_target:
            return False
        if self.fuel and self.fuel.lower() != 'any' and self.fuel.lower() != (lot.fuel or '').lower():
            return False
        if (
            self.transmission
            and self.transmission.lower() != 'any'
            and self.transmission.lower() not in (lot.transmission or '').lower()
        ):
            return False
        if self.accepted_categories:
            cats = [c.lower() for c in self.accepted_categories]
            if (lot.category or '').lower() not in cats:
                return False
        if self.accepted_damage:
            dmgs = [d.lower() for d in self.accepted_damage]
            if not any(d in (lot.primary_damage or '').lower() for d in dmgs):
                return False
        return True

    def summary_line(self) -> str:
        make_str = self.make or 'Any'
        model_str = self.model or 'Any'
        cap_str = f"£{self.max_hammer_bid:,.0f} cap" if self.max_hammer_bid else "no bid cap"
        return (
            f"{make_str} · {model_str} · {self.year_from}–{self.year_to} · "
            f"{self.max_mileage:,} mi max · £{self.min_profit_target:,.0f} profit target · {cap_str}"
        )

    def __str__(self):
        return self.name


class VehicleLot(models.Model):
    """Represents a car lot from Copart UK, Deal Desk manual entry, or Demo inventory."""

    VEHICLE_TYPE_CARS = 'Cars'

    source = models.CharField(max_length=60, default='Copart UK')
    lot_ref = models.CharField(max_length=64, unique=True)
    source_url = models.URLField(max_length=500, blank=True)
    vehicle_type = models.CharField(max_length=40, default=VEHICLE_TYPE_CARS)

    title = models.CharField(max_length=200)
    year = models.PositiveIntegerField(default=2020)
    make = models.CharField(max_length=80)
    model = models.CharField(max_length=80)
    trim = models.CharField(max_length=120, blank=True)
    mileage = models.PositiveIntegerField(default=0)
    category = models.CharField(max_length=40, default='N')
    primary_damage = models.CharField(max_length=80, default='Front end')
    secondary_damage = models.CharField(max_length=80, blank=True)
    fuel = models.CharField(max_length=40, default='Petrol')
    transmission = models.CharField(max_length=60, default='Automatic')
    body_style = models.CharField(max_length=60, default='Hatchback')
    colour = models.CharField(max_length=40, blank=True)
    engine_cc = models.CharField(max_length=40, blank=True)
    keys_available = models.CharField(max_length=40, default='Yes')
    running_condition = models.CharField(max_length=80, default='Runs and drives')
    v5_available = models.CharField(max_length=20, default='Yes')
    vin = models.CharField(max_length=40, blank=True)
    registration = models.CharField(max_length=20, blank=True)

    auction_location = models.CharField(max_length=100, default='Newbury')
    auction_ends_at = models.DateTimeField(default=timezone.now)
    current_bid = models.FloatField(default=0.0)
    buy_it_now = models.FloatField(null=True, blank=True)
    estimated_retail_value = models.FloatField(default=0.0)
    vat_applicable = models.BooleanField(default=False)

    fee_mode = models.CharField(max_length=20, default='Manual')
    copart_tier = models.CharField(max_length=5, default='B')
    copart_bid_method = models.CharField(max_length=20, default='Live')

    conservative_resale = models.FloatField(default=12500.0)
    repair_total = models.FloatField(default=1450.0)
    hidden_damage_reserve = models.FloatField(default=750.0)
    transport_cost = models.FloatField(default=250.0)
    other_costs = models.FloatField(default=350.0)
    fee_rate = models.FloatField(default=12.0)
    fixed_fees = models.FloatField(default=180.0)
    target_profit = models.FloatField(default=2000.0)
    days_to_sale = models.PositiveIntegerField(default=21)

    images = models.JSONField(default=list, blank=True)
    parts_breakdown = models.JSONField(default=list, blank=True)
    comparables = models.JSONField(default=dict, blank=True)
    history_checks = models.JSONField(default=list, blank=True)
    verification_flags = models.JSONField(default=dict, blank=True)
    notes = models.TextField(blank=True)

    is_watchlisted = models.BooleanField(default=False)
    is_demo = models.BooleanField(default=False)
    status = models.CharField(max_length=20, default='active')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def is_car(self) -> bool:
        """Enforce Cars-only scope (exclude vans, commercials, motorcycles, plant)."""
        vtype = (self.vehicle_type or '').lower()
        excluded = ('van', 'commercial', 'motorcycle', 'hgv', 'plant', 'caravan', 'agricultural')
        if any(word in vtype for word in excluded):
            return False
        body = (self.body_style or '').lower()
        if any(word in body for word in ('panel van', 'box van', 'tipper', 'dropside', 'luton')):
            return False
        return True

    def compute_metrics(self) -> dict:
        from trading.services.calculator import calculate_deal_metrics

        return calculate_deal_metrics(
            resale=self.conservative_resale,
            current_bid=self.current_bid,
            repair_total=self.repair_total,
            hidden_reserve=self.hidden_damage_reserve,
            transport=self.transport_cost,
            other_costs=self.other_costs,
            fee_rate=self.fee_rate,
            fixed_fees=self.fixed_fees,
            target_profit=self.target_profit,
            days_to_sale=self.days_to_sale,
            vat_applicable=self.vat_applicable,
        )

    def __str__(self):
        return f"{self.lot_ref} · {self.title}"


class BusinessVehicle(models.Model):
    """Real or trial vehicle purchase tracked in My Business P&L ledger."""

    vehicle_name = models.CharField(max_length=160)
    purchase_date = models.DateField(default=timezone.now)
    purchase_price = models.FloatField(default=0.0)
    auction_fees = models.FloatField(default=0.0)
    repair_expenses = models.FloatField(default=0.0)
    other_expenses = models.FloatField(default=0.0)
    sale_proceeds = models.FloatField(default=0.0)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def total_invested(self) -> float:
        return round(
            self.purchase_price + self.auction_fees + self.repair_expenses + self.other_expenses, 2
        )

    @property
    def is_sold(self) -> bool:
        return self.sale_proceeds > 0

    @property
    def realised_profit(self) -> float:
        if not self.is_sold:
            return 0.0
        return round(self.sale_proceeds - self.total_invested, 2)

    def __str__(self):
        return self.vehicle_name


class IntegrationConfig(models.Model):
    """Status and operator notes for external data providers."""

    key = models.CharField(max_length=60, unique=True)
    name = models.CharField(max_length=100)
    status = models.CharField(max_length=40, default='Not connected')
    description = models.TextField(blank=True)
    provider_url = models.URLField(blank=True)
    notes = models.TextField(blank=True)

    def __str__(self):
        return f"{self.name} ({self.status})"
