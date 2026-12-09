from django.contrib import admin
from project_audit.dashboard import dashboard as audit_dashboard
from django.contrib.auth import views as auth
from django.urls import include, path
from rest_framework.routers import SimpleRouter
from workspaces import api, views

router = SimpleRouter()
router.register("customers", api.Customers, basename="customer-api")
router.register("invoices", api.Invoices, basename="invoice-api")
router.register("snapshots", api.Snapshots, basename="snapshot-api")

urlpatterns = [
    path("admin/logs/", audit_dashboard, name="project-audit-dashboard"),
    path("admin/", admin.site.urls),
    path("", views.home, name="home"),
    path("login/", auth.LoginView.as_view(), name="login"),
    path("register/", views.register, name="register"),
    path("logout/", auth.LogoutView.as_view(), name="logout"),
    path("new-workspace/", views.workspace_create, name="workspace-create"),
    path("w/<slug:slug>/", views.dashboard, name="dashboard"),
    path("w/<slug:slug>/<str:kind>/new/", views.record_form, name="record-create"),
    path("w/<slug:slug>/<str:kind>/<int:pk>/", views.record_form, name="record-edit"),
    path("w/<slug:slug>/<str:kind>/<int:pk>/delete/", views.record_delete, name="record-delete"),
    path("w/<slug:slug>/team/", views.team, name="team"),
    path("w/<slug:slug>/team/<int:pk>/remove/", views.team_remove, name="team-remove"),
    path("w/<slug:slug>/snapshot/", views.snapshot_create, name="snapshot-create"),
    path("api/<slug:slug>/", include(router.urls)),
]
