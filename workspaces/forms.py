from django import forms
from django.contrib.auth import get_user_model
from .models import Customer, Invoice, Membership, Workspace


class WorkspaceForm(forms.ModelForm):
    class Meta:
        model = Workspace
        fields = ["name", "slug"]
        help_texts = {"slug": "Short URL segment, for example studio-north."}


class ScopedForm(forms.ModelForm):
    def __init__(self, *args, workspace, **kwargs):
        super().__init__(*args, **kwargs)
        self.workspace = workspace
        self.instance.workspace = workspace

    def unique_in_workspace(self, name):
        value = self.cleaned_data[name]
        queryset = self._meta.model.objects.filter(workspace=self.workspace, **{name: value})
        if queryset.exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("This value already exists in this workspace.")
        return value


class CustomerForm(ScopedForm):
    class Meta:
        model = Customer
        fields = ["company", "contact_name", "email"]

    def clean_email(self):
        self.cleaned_data["email"] = self.cleaned_data["email"].lower()
        return self.unique_in_workspace("email")


class InvoiceForm(ScopedForm):
    class Meta:
        model = Invoice
        fields = ["reference", "customer", "amount", "status", "due_on"]
        widgets = {"due_on": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def __init__(self, *args, workspace, **kwargs):
        super().__init__(*args, workspace=workspace, **kwargs)
        self.fields["customer"].queryset = workspace.customers.all()

    def clean_reference(self):
        return self.unique_in_workspace("reference")


class MembershipForm(forms.Form):
    username = forms.CharField(max_length=150, help_text="The user must already have an account.")
    role = forms.ChoiceField(choices=[(Membership.Role.EDITOR, "Editor"), (Membership.Role.VIEWER, "Viewer")])

    def clean_username(self):
        try:
            return get_user_model().objects.get(username=self.cleaned_data["username"], is_active=True)
        except get_user_model().DoesNotExist as exc:
            raise forms.ValidationError("No active account with this username.") from exc
