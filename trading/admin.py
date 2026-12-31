from django.contrib import admin

from trading.models import (
    BusinessVehicle,
    IntegrationConfig,
    SearchProfile,
    VehicleLot,
    WorkspaceSettings,
)

admin.site.register(WorkspaceSettings)
admin.site.register(SearchProfile)
admin.site.register(VehicleLot)
admin.site.register(BusinessVehicle)
admin.site.register(IntegrationConfig)
