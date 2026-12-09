from datetime import timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Customer, Invoice, Membership, Snapshot, Workspace
from .tasks import generate_snapshot


class OrbitDeskTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        model = get_user_model()
        cls.owner = model.objects.create_user("owner")
        cls.editor = model.objects.create_user("editor")
        cls.viewer = model.objects.create_user("viewer")
        cls.outsider = model.objects.create_user("outsider")
        cls.a = Workspace.objects.create(name="North", slug="north")
        cls.b = Workspace.objects.create(name="South", slug="south")
        Membership.objects.create(user=cls.owner, workspace=cls.a, role="owner")
        Membership.objects.create(user=cls.editor, workspace=cls.a, role="editor")
        Membership.objects.create(user=cls.viewer, workspace=cls.a, role="viewer")
        Membership.objects.create(user=cls.outsider, workspace=cls.b, role="owner")
        cls.c1 = Customer.objects.create(workspace=cls.a, company="North client", email="hello@example.test")
        cls.c2 = Customer.objects.create(workspace=cls.b, company="South client", email="hello@example.test")
        cls.due = timezone.localdate() + timedelta(days=5)
        for workspace, customer in [(cls.a, cls.c1), (cls.b, cls.c2)]:
            Invoice.objects.create(workspace=workspace, customer=customer, reference="INV-1", amount=Decimal("10.50"), status="paid", due_on=cls.due)

    def login_api(self, user):
        api = APIClient()
        api.force_login(user)
        return api

    def test_account_pages_and_signup_no_existing_tenant(self):
        self.assertRedirects(self.client.get("/"), "/login/?next=/")
        self.assertContains(self.client.get("/login/"), "Sign in")
        self.assertContains(self.client.get("/register/"), "Create account")
        self.assertRedirects(self.client.post("/register/", {
            "username": "newuser", "password1": "SafeOrbits&789!", "password2": "SafeOrbits&789!",
            "is_staff": True, "role": "owner", "workspace": self.a.pk,
        }), "/")
        user = get_user_model().objects.get(username="newuser")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.membership_set.exists())
        self.assertContains(self.client.get("/"), "No workspaces yet")
        self.assertEqual(self.client.get("/w/north/").status_code, 404)
        self.assertRedirects(self.client.post("/new-workspace/", {"name": "My own studio", "slug": "mine"}), "/w/mine/")
        self.assertEqual(user.membership_set.get().role, "owner")

    def test_signup_then_signin_and_logout(self):
        self.client.post("/register/", {"username": "testmate", "password1": "Verified&1234Ab", "password2": "Verified&1234Ab"})
        self.assertEqual(self.client.get("/logout/").status_code, 405)
        self.assertRedirects(self.client.post("/logout/"), "/login/")
        self.assertRedirects(self.client.post("/login/", {"username": "testmate", "password": "Verified&1234Ab"}), "/")

    def test_workspace_hidden_and_dashboard_has_only_own_data(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get("/w/south/").status_code, 404)
        response = self.client.get("/w/north/")
        self.assertContains(response, "North client")
        self.assertNotContains(response, "South client")
        self.assertEqual(self.client.get(f"/w/north/customer/{self.c2.pk}/").status_code, 404)

    def test_api_scoped_read_and_guessed_foreign_pk(self):
        api = self.login_api(self.owner)
        response = api.get("/api/north/customers/")
        self.assertEqual(response.json()["count"], 1)
        self.assertEqual(response.json()["results"][0]["workspace"], "north")
        self.assertEqual(api.get("/api/south/customers/").status_code, 404)
        self.assertEqual(api.get(f"/api/north/customers/{self.c2.pk}/").status_code, 404)
        self.assertEqual(api.patch(f"/api/north/customers/{self.c2.pk}/", {"company": "Changed"}, format="json").status_code, 404)

    def test_reject_cross_tenant_invoice_customer_and_ignore_forged_workspace(self):
        api = self.login_api(self.editor)
        data = {"reference": "INV-2", "customer": self.c2.pk, "amount": "25.50", "due_on": str(self.due), "workspace": self.b.slug}
        response = api.post("/api/north/invoices/", data, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("customer", response.json())
        data["customer"] = self.c1.pk
        response = api.post("/api/north/invoices/", data, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(Invoice.objects.get(reference="INV-2").workspace_id, self.a.pk)

    def test_html_customer_form_and_duplicate_case_normalization(self):
        self.client.force_login(self.editor)
        self.assertRedirects(self.client.post("/w/north/customer/new/", {"company": "Orchard", "email": "Hi@orchard.test"}), "/w/north/")
        self.assertTrue(self.a.customers.filter(email="hi@orchard.test").exists())
        response = self.client.post("/w/north/customer/new/", {"company": "Orchard 2", "email": "HI@orchard.test"})
        self.assertContains(response, "This value already exists")
        self.assertFalse(self.b.customers.filter(email="hi@orchard.test").exists())

    def test_html_invoice_picker_and_amount_validation(self):
        self.client.force_login(self.editor)
        response = self.client.get("/w/north/invoice/new/")
        self.assertContains(response, "North client")
        self.assertNotContains(response, "South client")
        data = {"reference": "INV-3", "customer": self.c1.pk, "due_on": str(self.due), "amount": "-1", "status": "draft"}
        self.assertContains(self.client.post("/w/north/invoice/new/", data), "greater than or equal")
        data["amount"] = "30.00"
        self.assertRedirects(self.client.post("/w/north/invoice/new/", data), "/w/north/")
        invoice = self.a.invoices.get(reference="INV-3")
        self.assertContains(self.client.get(reverse("record-edit", args=["north", "invoice", invoice.pk])), "INV-3")

    def test_read_only_viewer_and_owner_only_delete(self):
        api = self.login_api(self.viewer)
        self.assertEqual(api.get("/api/north/invoices/").status_code, 200)
        self.assertEqual(api.post("/api/north/customers/", {}, format="json").status_code, 403)
        self.assertEqual(api.post("/api/north/snapshots/generate/").status_code, 403)
        self.client.force_login(self.viewer)
        self.assertNotContains(self.client.get("/w/north/"), "New invoice")
        self.assertEqual(self.client.post("/w/north/customer/new/", {}).status_code, 403)
        api.force_login(self.editor)
        self.assertEqual(api.delete(f"/api/north/customers/{self.c1.pk}/").status_code, 403)
        api.force_login(self.owner)
        self.assertEqual(api.delete(f"/api/north/customers/{self.c1.pk}/").status_code, 409)
        invoice = self.a.invoices.get()
        self.assertEqual(api.delete(f"/api/north/invoices/{invoice.pk}/").status_code, 204)
        self.assertEqual(api.delete(f"/api/north/customers/{self.c1.pk}/").status_code, 204)
        self.assertTrue(self.b.customers.filter(pk=self.c2.pk).exists())

    def test_owner_manage_team_and_cannot_remove_owner(self):
        self.client.force_login(self.owner)
        self.assertRedirects(self.client.post("/w/north/team/", {"username": "outsider", "role": "viewer"}), "/w/north/team/")
        target = self.a.memberships.get(user=self.outsider)
        self.assertEqual(target.role, "viewer")
        self.assertContains(self.client.post("/w/north/team/", {"username": "owner", "role": "viewer"}), "Owner memberships cannot be modified")
        owner = self.a.memberships.get(user=self.owner)
        self.assertEqual(self.client.post(f"/w/north/team/{owner.pk}/remove/").status_code, 404)
        self.assertRedirects(self.client.post(f"/w/north/team/{target.pk}/remove/"), "/w/north/team/")
        self.assertFalse(self.a.memberships.filter(pk=target.pk).exists())
        self.assertTrue(self.b.memberships.filter(user=self.outsider).exists())

    def test_celery_eager_snapshot_has_scoped_aggregates_and_is_repeat_safe(self):
        Invoice.objects.create(workspace=self.a, customer=self.c1, reference="INV-2", amount=Decimal("13.50"), status="paid", due_on=self.due)
        api = self.login_api(self.editor)
        response = api.post("/api/north/snapshots/generate/")
        self.assertEqual(response.status_code, 202)
        result = Snapshot.objects.get(pk=response.json()["id"])
        self.assertEqual(result.state, "ready")
        self.assertEqual(result.data["customers"], 1)
        self.assertEqual(Decimal(result.data["invoices"]["paid"]["total"]), Decimal("24.00"))
        self.assertEqual(result.data["invoices"]["paid"]["count"], 2)
        completed = result.completed_at
        generate_snapshot(result.pk)
        result.refresh_from_db()
        self.assertEqual(result.completed_at, completed)
        self.assertEqual(self.b.snapshots.count(), 0)

    def test_real_form_csrf_protection(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        self.assertEqual(client.post("/w/north/customer/new/", {"company":"No token","email":"no@example.test"}).status_code, 403)
        self.assertEqual(client.post("/api/north/customers/", {"company":"No token","email":"no@example.test"}).status_code, 403)

    def test_dashboard_pagination_and_static_reference(self):
        for i in range(14):
            Customer.objects.create(workspace=self.a, company=f"P-{i:02}", email=f"a{i}@example.test")
        self.client.force_login(self.owner)
        first = self.client.get("/w/north/")
        self.assertContains(first, "Page 1 of 2")
        self.assertContains(first, "/static/workspace.svg")
        self.assertContains(first, "/static/orbit.css")
        second = self.client.get("/w/north/?customer_page=2")
        self.assertContains(second, "Page 2 of 2")
