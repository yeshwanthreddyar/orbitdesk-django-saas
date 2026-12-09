from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404
from .models import Membership


def membership_for(user, slug):
    return get_object_or_404(Membership.objects.select_related("workspace"), user=user, workspace__slug=slug)


def require_write(member, owner_only=False):
    roles = (Membership.Role.OWNER,) if owner_only else (Membership.Role.OWNER, Membership.Role.EDITOR)
    if member.role not in roles:
        raise PermissionDenied("Your workspace role does not allow this action.")
