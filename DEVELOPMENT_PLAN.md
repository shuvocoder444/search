# AI Motor Trader — Final Software Development Plan (Python / Django + Edmate)

> **Reference Design:** `https://ai-motor-trader-9zgr5c.pliantchant17.chatgpt.site/`  
> **UI Template:** `D:\product searching\edmate-learning-dashboard-html-template\edmate`  
> **Target Scope:** UK **Cars Only** (`Vehicles Under 7.5 Tonnes` / `VEHTYPE_V` — excluding Vans, Commercials, Motorcycles, Plant)

---

## 1. Final Tech Stack
- **Backend Framework:** **Python 3.12 + Django 6.0.8**
- **Database:** **SQLite** (zero-config local development) — PostgreSQL-ready (`psycopg2-binary` installed)
- **Frontend / UI:** **Edmate HTML/Bootstrap 5 Template** (`assets/css/bootstrap.min.css`, `main.css`, Phosphor Icons, ApexCharts, DataTables) customized with **AI Motor Trader** design tokens (`#14232d` dark slate sidebar, `#087f65` green primary accent, `#25413f` / `#6de6bc` active nav, `#f4f6f8` workspace background)
- **Testing:** Django `TestCase` (`python manage.py test`)

---

## 2. Core Data Models (`trading/models.py`)
1. **`WorkspaceSettings`**: `fee_rate` (`12.0`), `fixed_fees` (`180`), `transport_cost` (`250`), `other_costs` (`350`), `min_risk_reserve` (`750`), `min_profit_target` (`2000`).
2. **`SearchProfile`**: `name`, `make`, `model`, `year_from`, `year_to`, `max_hammer_bid`, `max_mileage`, `min_profit_target`, `fuel`, `transmission`, `accepted_categories` (`N,S,Unrecorded,X`), `accepted_damage`, `is_active`.
3. **`VehicleLot`**: `source`, `lot_ref`, `source_url`, `vehicle_type` (Cars only), `title`, `year`, `make`, `model`, `trim`, `mileage`, `category`, `primary_damage`, `secondary_damage`, `fuel`, `transmission`, `body_style`, `colour`, `engine_cc`, `keys_available`, `running_condition`, `v5_available`, `auction_location`, `auction_ends_at`, `current_bid`, `buy_it_now`, `vat_applicable`, `fee_mode`, `copart_tier`, `copart_bid_method`, `conservative_resale`, `repair_total`, `hidden_damage_reserve`, `transport_cost`, `other_costs`, `target_profit`, `fee_rate`, `fixed_fees`, `images_json`, `parts_json`, `comparables_json`, `history_json`, `verification_flags_json`, `is_watchlisted`, `is_demo`, `status`.
4. **`BusinessVehicle`**: `vehicle_name`, `purchase_date`, `purchase_price`, `auction_fees`, `repair_expenses`, `other_expenses`, `sale_proceeds`, `notes`.

---

## 3. Verified Financial Engine (`trading/services/calculator.py`)
- `estimated_auction_fees = current_bid * (fee_rate / 100) + fixed_fees`
- `total_cost = current_bid + repair_total + hidden_damage_reserve + transport_cost + other_costs + estimated_auction_fees`
- `profit_at_current_bid = conservative_resale - total_cost`
- `return_on_cost_pct = (profit_at_current_bid / total_cost) * 100`
- `recommended_max_bid = round_to_10((conservative_resale - fixed_fees - repair_total - hidden_damage_reserve - transport_cost - other_costs - target_profit) / (1 + fee_rate / 100))`
- `downside_profit = (conservative_resale * 0.90) - (total_cost + repair_total * 0.25)`

---

## 4. All 11 Workspace Screens & 4 Modals
1. **Opportunity Radar** (`/radar/`) — Profile scanner, Cars-only, 60s auto-refresh, KPI strip, live countdowns, watchlist toggle.
2. **Deal Desk** (`/desk/`) — Saved listings, `+ Add vehicle` modal (with Copart Lot URL importer & Copart fee schedule), CSV import, filters & sorting.
3. **Vehicle History** (`/history/`) — Red-flag engine, MOT/Insurance/Finance/Valuation test lab (`Run fictional example` & JSON analyzer).
4. **Demo Overview** (`/`) — 4 KPIs, Top 6 opportunities, Upcoming auctions, Search profiles summary.
5. **Car Finder** (`/finder/`) — Search & filter inventory (`Category`, `Profile`, `Sort`).
6. **Search Profiles** (`/profiles/`) — CRUD + Pause/Activate + `Search this profile`.
7. **Vehicle Investigator** (`/reports/`) — Lot lookup + full inventory table.
8. **Watchlist** (`/watchlist/`) — Saved cars with live countdowns.
9. **Bid Calculator** (`/calculator/`) — Manual estimate or lot-linked calculator with `Save / Reset lot assumptions`.
10. **My Business** (`/business/`) — Stock & P&L ledger, `+ Add business vehicle` modal, `Export CSV`.
11. **Integrations & Settings** (`/settings/`) — 7 integration cards, Default deal assumptions, JSON backup/import/reset.
- **5-Tab Vehicle Investigation Modal:** `Overview`, `History`, `Parts & damage` (eBay UK search links), `Comparables`, `Financials`.
