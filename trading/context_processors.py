from trading.models import VehicleLot, WorkspaceSettings


def workspace_context(request):
    """Inject global sidebar watchlist count and workspace settings into every template."""
    try:
        watchlist_count = VehicleLot.objects.filter(is_watchlisted=True).count()
        settings_obj = WorkspaceSettings.get_solo()
    except Exception:
        watchlist_count = 0
        settings_obj = None
    return {
        'watchlist_count': watchlist_count,
        'workspace_settings': settings_obj,
    }
