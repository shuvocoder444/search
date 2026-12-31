from django.urls import path

from trading import views

urlpatterns = [
    path('', views.demo_overview, name='overview'),
    path('radar/', views.opportunity_radar, name='radar'),
    path('desk/', views.deal_desk, name='desk'),
    path('history/', views.vehicle_history, name='history'),
    path('finder/', views.car_finder, name='finder'),
    path('profiles/', views.search_profiles, name='profiles'),
    path('reports/', views.vehicle_investigator, name='reports'),
    path('watchlist/', views.watchlist_view, name='watchlist'),
    path('calculator/', views.bid_calculator, name='calculator'),
    path('business/', views.my_business, name='business'),
    path('settings/', views.integrations_settings, name='settings'),
    # Action & API endpoints
    path('api/lots/<str:lot_ref>/', views.lot_detail_api, name='lot_detail_api'),
    path('api/lots/<str:lot_ref>/watchlist/', views.toggle_watchlist, name='toggle_watchlist'),
    path('api/lots/<str:lot_ref>/to-business/', views.add_lot_to_business, name='add_lot_to_business'),
    path('api/copart/preview/', views.copart_preview_api, name='copart_preview_api'),
    path('radar/sync-copart/', views.sync_copart_radar, name='sync_copart_radar'),
    path('business/export-csv/', views.export_business_csv, name='export_business_csv'),
    path('settings/backup-export/', views.export_backup_json, name='export_backup_json'),
]
