import logging
import time

from allauth.account.adapter import DefaultAccountAdapter
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.socialaccount.providers.base.constants import AuthError
from django.core.mail import mail_admins
from django.shortcuts import redirect

from .models import PreapprovedEmail

logger = logging.getLogger(__name__)

# A failed Keycloak sign-in is retried once in this window; a second failure shows the error page
LOGIN_RETRY_WINDOW_SECONDS = 60
LOGIN_RETRY_SESSION_KEY = 'keycloak_login_retry_at'


class LocalSignupClosedAdapter(DefaultAccountAdapter):
    """Accounts are created in Keycloak only. A local sign-up would make an active
    Django user with a password, skipping Keycloak, its 2FA and the admin approval."""

    def is_open_for_signup(self, request):
        return False


class KeycloakApprovalAdapter(DefaultSocialAccountAdapter):

    def is_open_for_signup(self, request, sociallogin):
        # The default asks the account adapter, which is closed above
        return True

    def on_authentication_error(self, request, provider, error=None, exception=None, extra_context=None):
        # allauth shows its error page without logging anything, so the cause is lost otherwise
        # allauth passes state_id (and no state) when the callback's state is not in the session
        state_lost = 'state_id' in (extra_context or {})
        # %r for the query-string values: they are visitor input and could hold newlines
        logger.warning(
            'Keycloak sign-in failed: error=%s state_lost=%s keycloak_error=%r (%r) exception=%r user=%s',
            error, state_lost, request.GET.get('error'), request.GET.get('error_description'),
            exception, getattr(request.user, 'pk', None), exc_info=exception,
        )
        if error == AuthError.CANCELLED:
            return  # the user's choice: allauth sends them to the cancelled page
        if request.user.is_authenticated:
            # Usually the callback reloaded after a successful sign-in (its code works only once)
            raise ImmediateHttpResponse(redirect('/'))
        # The usual cause is a lost or expired state (sign-in page left open, or finished in
        # another tab or browser): a fresh sign-in fixes it. Only once per window, so a lasting
        # failure (Keycloak unreachable, wrong secret) shows the error page instead of a loop.
        last_retry = request.session.get(LOGIN_RETRY_SESSION_KEY, 0)
        if time.time() - last_retry > LOGIN_RETRY_WINDOW_SECONDS:
            request.session[LOGIN_RETRY_SESSION_KEY] = time.time()
            raise ImmediateHttpResponse(redirect('openid_connect_login', provider_id='keycloak'))

    def pre_social_login(self, request, sociallogin):
        if sociallogin.is_existing and not sociallogin.user.is_active:
            request.session['pending_approval'] = True
            request.session['pending_user_name'] = sociallogin.user.get_full_name() or sociallogin.user.email
            raise ImmediateHttpResponse(redirect('account_pending_approval'))

    def save_user(self, request, sociallogin, form=None):
        is_new = not sociallogin.user.pk
        user = super().save_user(request, sociallogin, form)
        if is_new and self._is_preapproved(sociallogin, user):
            self._notify_admins(request, user, preapproved=True)
        elif is_new:
            user.is_active = False
            user.save(update_fields=['is_active'])
            self._notify_admins(request, user)
            request.session['pending_approval'] = True
            request.session['pending_user_name'] = user.get_full_name() or user.email
            raise ImmediateHttpResponse(redirect('account_pending_approval'))
        return user

    def _is_preapproved(self, sociallogin, user):
        # Keycloak must have verified the email, or anyone could register with a listed address
        email = (user.email or '').lower()
        verified = any(a.verified and a.email.lower() == email for a in sociallogin.email_addresses)
        return verified and PreapprovedEmail.covers(email)

    def _notify_admins(self, request, user, preapproved=False):
        try:
            admin_url = request.build_absolute_uri(
                f'/admin/accounts/user/{user.pk}/change/'
            )
            if preapproved:
                subject = f'[EnergyGuard] New pre-approved user: {user.email}'
                intro = 'A new user on the pre-approved list registered and was activated automatically.'
                action = f'User: {admin_url}'
            else:
                subject = f'[EnergyGuard] New user pending approval: {user.email}'
                intro = 'A new user registered and is awaiting approval.'
                action = f'Approve here: {admin_url}'
            mail_admins(
                subject=subject,
                message=(
                    f'{intro}\n\n'
                    f'Name: {user.get_full_name()}\n'
                    f'Email: {user.email}\n\n'
                    f'{action}'
                ),
            )
        except Exception:
            logger.exception('Failed to notify admins for new user %s', user.email)
