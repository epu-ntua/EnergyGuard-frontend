from allauth.account import views as allauth_account_views
from allauth.socialaccount import views as allauth_social_views
from django.urls import include, path, reverse_lazy
from django.views.generic import RedirectView, TemplateView
from accounts import views

_to_keycloak = RedirectView.as_view(url=reverse_lazy('openid_connect_login', kwargs={'provider_id': 'keycloak'}))


class _SocialSignupUnavailable(TemplateView):
    """allauth's social sign-up form would let the user type any email, unverified by Keycloak.
    Only a message to contact support is shown, and a POST creates nothing."""
    template_name = 'socialaccount/signup.html'

    def post(self, request, *args, **kwargs):
        return self.get(request, *args, **kwargs)

# allauth's own pages are not included wholesale (no `include('allauth.urls')`): its local
# sign-up, password, email and connection pages would let a user create or change a Django
# login that skips Keycloak and its 2FA. Only what the Keycloak sign-in flow needs is routed.
allauth_urlpatterns = [
    # /accounts/oidc/<provider_id>/login/ and .../login/callback/; the callback is registered in Keycloak
    path('', include('allauth.socialaccount.providers.openid_connect.urls')),
    path('3rdparty/login/cancelled/', allauth_social_views.login_cancelled, name='socialaccount_login_cancelled'),
    path('3rdparty/login/error/', allauth_social_views.login_error, name='socialaccount_login_error'),
    # allauth sends the user here when Keycloak's data is not enough to create the user automatically
    path('3rdparty/signup/', _SocialSignupUnavailable.as_view(), name='socialaccount_signup'),
    path('inactive/', allauth_account_views.account_inactive, name='account_inactive'),
]

# Names allauth or its templates reverse. Their local pages are closed, so they send the
# user to Keycloak instead; keeping the names avoids a NoReverseMatch error.
closed_allauth_urlpatterns = [
    path('login/', _to_keycloak, name='account_login'),
    path('signup/', _to_keycloak, name='account_signup'),
    path('password/reset/', _to_keycloak, name='account_reset_password'),
    path('password/change/', _to_keycloak, name='account_change_password'),
    path('password/set/', _to_keycloak, name='account_set_password'),
    path('email/', _to_keycloak, name='account_email'),
    path('confirm-email/', _to_keycloak, name='account_email_verification_sent'),
    path('reauthenticate/', _to_keycloak, name='account_reauthenticate'),
    path('3rdparty/', _to_keycloak, name='socialaccount_connections'),
]

urlpatterns = allauth_urlpatterns + closed_allauth_urlpatterns + [
    path('login/', _to_keycloak, name='login'),
    path('pending-approval/', views.pending_approval, name='account_pending_approval'),
    path('logout/', views.keycloak_logout, name='account_logout'),
    path('front-channel-logout/', views.keycloak_front_channel_logout, name='keycloak_front_channel_logout'),
    path('keycloak-register/', views.keycloak_register, name='keycloak_register'),
    path('profile/', views.profile, name='profile'),
    path('terms/accept/', views.accept_terms, name='accept_terms'),
    # path('keycloak-redirect/', views.keycloak_redirect, name='account_keycloak_redirect'),
    path('profile/update-picture/', views.update_profile_picture, name='update_profile_picture'),
    path('profile/reset-password/', views.reset_password, name='reset_password'),
    path('profile/privacy/export/', views.download_personal_data, name='download_personal_data'),
    path('profile/privacy/request/', views.create_privacy_request, name='create_privacy_request'),
    path('profile/privacy/request/<int:request_id>/cancel/', views.cancel_privacy_request_view, name='cancel_privacy_request'),
    path('team-management/', views.team_management, name='team_management'),
    path('invite/accept/<uuid:token>/', views.accept_invite, name='accept_invite'),
    path('invite/decline/<uuid:token>/', views.decline_invite, name='decline_invite'),
    path('invite/<int:invite_id>/resend/', views.resend_invite, name='resend_invite'),
    path('invite/<int:invite_id>/cancel/', views.cancel_invite, name='cancel_invite'),
    path('invite/<int:invite_id>/delete/', views.delete_invite, name='delete_invite'),
    path('team/remove-member/<int:user_id>/', views.remove_member, name='remove_member'),
    path('notifications/', views.notifications_list, name='notifications'),
    path('notifications/mark-all-read/', views.mark_all_notifications_read, name='mark_all_notifications_read'),
    path('notifications/<int:notification_id>/read/', views.read_notification, name='read_notification'),
    path('notifications/<int:notification_id>/status/', views.set_notification_read, name='set_notification_read'),
    path('notifications/poll/', views.poll_notifications, name='poll_notifications'),
    path('team/members-partial/', views.team_members_partial, name='team_members_partial'),
    path('team/pending-invites-partial/', views.pending_invites_partial, name='pending_invites_partial'),
]