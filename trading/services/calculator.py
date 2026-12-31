"""Financial & Maximum Bid calculation engine matching the AI Motor Trader prototype."""


def round_to_nearest_10(value: float) -> float:
    return float(round(value / 10.0) * 10)


def estimate_copart_uk_schedule_fee(
    hammer_bid: float,
    buyer_tier: str = 'B',
    bid_method: str = 'Live',
) -> float:
    """
    Estimate Copart UK buyer fees from published bands (used when Deal Desk Fee Mode = Schedule).
    Tier A (frequent/volume buyers) has slightly lower fees than Tier B (standard).
    """
    bid = max(0.0, float(hammer_bid))
    if bid < 500:
        base = 85.0
    elif bid < 1000:
        base = 135.0
    elif bid < 2000:
        base = 220.0
    elif bid < 4000:
        base = 340.0
    elif bid < 6000:
        base = 460.0
    elif bid < 10000:
        base = 590.0
    else:
        base = bid * 0.065

    if buyer_tier.upper() == 'A':
        base *= 0.88
    if bid_method.lower() == 'preliminary':
        base += 20.0
    # Gate/environmental/admin fixed charge
    return round(base + 75.0, 2)


def calculate_deal_metrics(
    *,
    resale: float,
    current_bid: float,
    repair_total: float,
    hidden_reserve: float,
    transport: float,
    other_costs: float,
    fee_rate: float,
    fixed_fees: float,
    target_profit: float,
    days_to_sale: int = 21,
    vat_applicable: bool = False,
) -> dict:
    """
    Compute all deal profitability and maximum hammer bid metrics in GBP.

    Verified against prototype D1001:
      resale=12500, current_bid=4200, repair=1450, reserve=750, transport=250,
      other=350, fee_rate=12, fixed_fees=180, target_profit=2000
      -> fees=684, total_cost=7684, profit=4816, roc=62.7%, max_bid=6710, downside=3204
    """
    resale = float(resale or 0)
    current_bid = float(current_bid or 0)
    repair_total = float(repair_total or 0)
    hidden_reserve = float(hidden_reserve or 0)
    transport = float(transport or 0)
    other_costs = float(other_costs or 0)
    fee_rate = float(fee_rate or 0)
    fixed_fees = float(fixed_fees or 0)
    target_profit = float(target_profit or 0)
    days = max(1, int(days_to_sale or 21))

    vat_amount = round(current_bid * 0.20, 2) if vat_applicable else 0.0
    effective_bid = current_bid + vat_amount

    estimated_fees = round(effective_bid * (fee_rate / 100.0) + fixed_fees, 2)
    total_cost = round(
        effective_bid + repair_total + hidden_reserve + transport + other_costs + estimated_fees,
        2,
    )
    profit_at_current_bid = round(resale - total_cost, 2)
    return_on_cost_pct = round((profit_at_current_bid / total_cost) * 100.0, 1) if total_cost > 0 else 0.0

    vat_multiplier = 1.20 if vat_applicable else 1.0
    denominator = vat_multiplier * (1.0 + fee_rate / 100.0)
    numerator = resale - fixed_fees - repair_total - hidden_reserve - transport - other_costs - target_profit
    raw_max_bid = numerator / denominator if denominator > 0 else 0.0
    recommended_max_bid = max(0.0, round_to_nearest_10(raw_max_bid))

    downside_profit = round((resale * 0.90) - (total_cost + repair_total * 0.25))
    profit_per_day = round(profit_at_current_bid / days, 2)

    if current_bid <= recommended_max_bid and profit_at_current_bid >= target_profit:
        status_message = 'Current bid is within the modelled ceiling.'
        meets_rules = True
    elif current_bid <= recommended_max_bid:
        status_message = 'Within max bid ceiling, but below target profit.'
        meets_rules = False
    else:
        status_message = 'Current bid exceeds your recommended maximum hammer bid.'
        meets_rules = False

    return {
        'vat_amount': vat_amount,
        'estimated_auction_fees': estimated_fees,
        'total_cost': total_cost,
        'profit_at_current_bid': profit_at_current_bid,
        'return_on_cost_pct': return_on_cost_pct,
        'recommended_max_bid': recommended_max_bid,
        'downside_profit': downside_profit,
        'profit_per_day': profit_per_day,
        'status_message': status_message,
        'meets_rules': meets_rules,
    }
