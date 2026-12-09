from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from .forms import CustomerForm, InvoiceForm, MembershipForm, WorkspaceForm
from .models import Customer, Invoice, Membership, Snapshot
from .policy import membership_for, require_write
from .tasks import queue_snapshot


def context(request, member):
    return {
        "member": member, "workspace": member.workspace,
        "can_write": member.role != Membership.Role.VIEWER,
        "can_admin": member.role == Membership.Role.OWNER,
        "memberships": request.user.membership_set.select_related("workspace").order_by("workspace__name"),
    }


def register(request):
    if request.user.is_authenticated:
        return redirect('home')
    form = UserCreationForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        login(request, form.save())
        messages.success(request, 'Your account is ready. Create a workspace or ask an owner to add you.')
        return redirect('home')
    return render(request, 'registration/register.html', {'form': form})


@login_required
def home(request):
    memberships = request.user.membership_set.select_related("workspace").order_by("workspace__name")
    return render(request, "workspaces/home.html", {"memberships": memberships})


@login_required
def workspace_create(request):
    form = WorkspaceForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                workspace = form.save()
                Membership.objects.create(user=request.user, workspace=workspace, role=Membership.Role.OWNER)
            return redirect("dashboard", slug=workspace.slug)
        except IntegrityError:
            form.add_error("slug", "This URL is already in use.")
    return render(request, "workspaces/form.html", {"form": form, "title": "Create workspace", "hint": "Keep each business separate with its own customers, invoices, and team."})


@login_required
def dashboard(request, slug):
    member = membership_for(request.user, slug)
    workspace = member.workspace
    invoices = workspace.invoices.select_related("customer")
    totals = {row["status"]: row["total"] for row in invoices.values("status").annotate(total=Sum("amount"))}
    return render(request, "workspaces/dashboard.html", context(request, member) | {
        "customers": Paginator(workspace.customers.all(), 12).get_page(request.GET.get("customer_page")),
        "customer_count": workspace.customers.count(),
        "invoice_count": workspace.invoices.count(),
        "invoices": Paginator(invoices, 12).get_page(request.GET.get("invoice_page")), "paid": totals.get("paid", 0), "open_amount": totals.get("sent", 0),
        "snapshots": workspace.snapshots.all()[:5],
    })


@login_required
def record_form(request, slug, kind, pk=None):
    member = membership_for(request.user, slug)
    require_write(member)
    model, form_class = get_record_kind(kind)
    instance = get_object_or_404(model, workspace=member.workspace, pk=pk) if pk is not None else None
    form = form_class(request.POST if request.method == "POST" else None, instance=instance, workspace=member.workspace)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                form.save()
            messages.success(request, f"{kind.capitalize()} saved.")
            return redirect("dashboard", slug=slug)
        except IntegrityError:
            form.add_error(None, "This record conflicts with another record in the workspace.")
    return render(request, "workspaces/form.html", context(request, member) | {
        "form": form, "title": f"{'Edit' if pk else 'Add'} {kind}",
        "hint": "This record belongs only to your current workspace.",
    })


def get_record_kind(kind):
    from django.http import Http404
    if kind == "customer":
        return Customer, CustomerForm
    if kind == "invoice":
        return Invoice, InvoiceForm
    raise Http404("Unknown record type")


@login_required
@require_POST
def record_delete(request, slug, kind, pk):
    member = membership_for(request.user, slug)
    require_write(member, owner_only=True)
    model, _ = get_record_kind(kind)
    record = get_object_or_404(model, workspace=member.workspace, pk=pk)
    try:
        record.delete()
        messages.success(request, f"{kind.capitalize()} deleted.")
    except ProtectedError:
        messages.error(request, "Delete the linked invoices before removing this customer.")
    return redirect("dashboard", slug=slug)


@login_required
def team(request, slug):
    member = membership_for(request.user, slug)
    require_write(member, owner_only=True)
    form = MembershipForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        user = form.cleaned_data["username"]
        with transaction.atomic():
            current, created = Membership.objects.select_for_update().get_or_create(
                workspace=member.workspace, user=user, defaults={"role": form.cleaned_data["role"]}
            )
            if current.role == Membership.Role.OWNER:
                form.add_error("username", "Owner memberships cannot be modified here.")
            else:
                if not created:
                    current.role = form.cleaned_data["role"]
                    current.save(update_fields=["role"])
                messages.success(request, "Workspace access saved.")
                return redirect("team", slug=slug)
    return render(request, "workspaces/team.html", context(request, member) | {
        "form": form, "team_members": member.workspace.memberships.select_related("user").order_by("user__username"),
    })


@login_required
@require_POST
def team_remove(request, slug, pk):
    member = membership_for(request.user, slug)
    require_write(member, owner_only=True)
    target = get_object_or_404(member.workspace.memberships.exclude(role=Membership.Role.OWNER), pk=pk)
    target.delete()
    messages.success(request, "Workspace access removed.")
    return redirect("team", slug=slug)


@login_required
@require_POST
def snapshot_create(request, slug):
    member = membership_for(request.user, slug)
    require_write(member)
    snapshot = queue_snapshot(member.workspace)
    if snapshot.state == Snapshot.State.FAILED:
        messages.error(request, "The report could not be queued. Check your worker and broker, then try again.")
    else:
        messages.success(request, "Report requested.")
    return redirect("dashboard", slug=slug)
