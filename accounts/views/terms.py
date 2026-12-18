from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect
from django.utils import timezone
from django.views.decorators.http import require_POST


@login_required
@require_POST
def accept_terms(request):
    """Accepting the current Terms of Service on the Datasets page: for users who signed up
    before them (new users accept them at sign-up in Keycloak). A repeated submit, or one
    sent before the Terms are live, changes nothing."""
    user = request.user
    if user.can_accept_current_terms:
        user.terms_accepted_at = timezone.now()
        user.save(update_fields=['terms_accepted_at'])
        messages.success(request, 'Thank you. You accepted the updated Terms and Conditions of Use / NDA.')
    return redirect('datasets_list')
