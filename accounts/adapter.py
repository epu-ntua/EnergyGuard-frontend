import logging
import time
from datetime import datetime, timezone as dt_timezone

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

# At sign-up the user accepts the Terms with the required checkbox of the theme's
# register.ftl, which Keycloak saves as the user attribute "terms_accepted". The
# acceptance time is the account's creation time: the checkbox carries no time, and one
# set in the browser could be forged, while createdTimestamp (milliseconds) is set by the
# server. Both reach the userinfo and the ID token through mappers of the dashboard's
# client. Users who signed up earlier accept later Terms on the Datasets page instead
# (accounts.views.accept_terms), so no time is ever read from an attribute a user can edit.
SIGNUP_TERMS_CLAIM = 'terms_accepted'
CREATED_CLAIM = 'created_timestamp'


def _claim(extra_data, name):
    """A claim from the userinfo, else the ID token; the last value if multivalued."""
    for source in ('userinfo', 'id_token'):
        value = (extra_data.get(source) or {}).get(name)
        if isinstance(value, list):
            value = value[-1] if value else None
        if value not in (None, ''):
            return value
    return None


def terms_accepted_at_from(extra_data):
    """When the user accepted the Terms at sign-up, from a Keycloak sign-in's claims, or None."""
    extra_data = extra_data or {}
    # Only accounts made through the sign-up form carry the checkbox: an account an
    # administrator created never saw the Terms, so its creation time proves nothing.
    if str(_claim(extra_data, SIGNUP_TERMS_CLAIM)).lower() not in ('true', 'on'):
        return None
    value = _claim(extra_data, CREATED_CLAIM)
    if value is None:
        return None
    try:
        return datetime.fromtimestamp(int(value) / 1000, tz=dt_timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        logger.warning('Unreadable %s claim: %r', CREATED_CLAIM, value)
        return None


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
        self._record_terms_acceptance(sociallogin)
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

    def _record_terms_acceptance(self, sociallogin):
        """Copy the sign-up acceptance time from Keycloak onto the user. A new user is not
        saved yet: save_user() saves the value with the rest of the account."""
        accepted_at = terms_accepted_at_from(sociallogin.account.extra_data)
        user = sociallogin.user
        # Only ever moves forward: the sign-up time must not replace a later acceptance
        # on the Datasets page, and a sign-in without the claims keeps what is recorded
        if accepted_at is None or (user.terms_accepted_at and accepted_at <= user.terms_accepted_at):
            return
        user.terms_accepted_at = accepted_at
        if sociallogin.is_existing:
            user.save(update_fields=['terms_accepted_at'])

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
