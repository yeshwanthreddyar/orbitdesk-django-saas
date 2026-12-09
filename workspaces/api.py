from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from .models import Customer, Invoice, Snapshot
from .policy import membership_for, require_write
from .tasks import queue_snapshot


class ScopedSerializer(serializers.ModelSerializer):
    workspace = serializers.SlugRelatedField(slug_field="slug", read_only=True)
    unique_field = None

    def validate(self, attrs):
        field = self.unique_field
        if field in attrs:
            workspace = self.context["workspace"]
            queryset = self.Meta.model.objects.filter(workspace=workspace, **{field: attrs[field]})
            if self.instance:
                queryset = queryset.exclude(pk=self.instance.pk)
            if queryset.exists():
                raise serializers.ValidationError({field: "This value already exists in this workspace."})
        return attrs


class CustomerSerializer(ScopedSerializer):
    unique_field = "email"

    class Meta:
        model = Customer
        fields = ["id", "workspace", "company", "contact_name", "email"]
        validators = []

    def validate_email(self, value):
        return value.lower()


class InvoiceSerializer(ScopedSerializer):
    unique_field = "reference"

    class Meta:
        model = Invoice
        fields = ["id", "workspace", "reference", "customer", "amount", "status", "due_on", "created_at"]
        validators = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        workspace = self.context.get("workspace")
        self.fields["customer"].queryset = workspace.customers.all() if workspace else Customer.objects.none()


class SnapshotSerializer(serializers.ModelSerializer):
    class Meta:
        model = Snapshot
        fields = ["id", "state", "data", "created_at", "completed_at"]
        read_only_fields = fields


class Page(PageNumberPagination):
    page_size = 20


class ScopedMixin:
    pagination_class = Page

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.member = membership_for(request.user, kwargs["slug"])

    def get_queryset(self):
        return super().get_queryset().filter(workspace=self.member.workspace)

    def get_serializer_context(self):
        return super().get_serializer_context() | {"workspace": self.member.workspace}


class Records(ScopedMixin, viewsets.ModelViewSet):
    def perform_create(self, serializer):
        require_write(self.member)
        self.save_record(serializer, workspace=self.member.workspace)

    def perform_update(self, serializer):
        require_write(self.member)
        self.save_record(serializer)

    def create(self, request, *args, **kwargs):
        require_write(self.member)
        return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        require_write(self.member)
        return super().update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        require_write(self.member, owner_only=True)
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response({"detail": "Delete the linked invoices first."}, status=status.HTTP_409_CONFLICT)

    def save_record(self, serializer, **kwargs):
        try:
            with transaction.atomic():
                serializer.save(**kwargs)
        except IntegrityError as exc:
            raise serializers.ValidationError("Record conflicts with an existing value.") from exc


class Customers(Records):
    queryset = Customer.objects.all()
    serializer_class = CustomerSerializer


class Invoices(Records):
    queryset = Invoice.objects.select_related("customer")
    serializer_class = InvoiceSerializer


class Snapshots(ScopedMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    queryset = Snapshot.objects.all()
    serializer_class = SnapshotSerializer

    @action(detail=False, methods=["post"])
    def generate(self, request, **kwargs):
        require_write(self.member)
        result = queue_snapshot(self.member.workspace)
        response_status = status.HTTP_503_SERVICE_UNAVAILABLE if result.state == Snapshot.State.FAILED else status.HTTP_202_ACCEPTED
        return Response(self.get_serializer(result).data, status=response_status)
