import datetime
import json

from django.contrib.admin.models import CHANGE, DELETION, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase, Client, RequestFactory, override_settings
from django.urls import reverse

from accounts.models import User

# Django's ModelBackend.get_user() checks is_active and returns None for
# inactive users, so force_login(inactive_user) produces AnonymousUser on the
# next request before any middleware runs.  To test that our middleware catches
# an inactive-but-authenticated session, we use AllowAllUsersModelBackend
# which skips that check, simulating a custom backend without the guard.
_ALLOW_ALL_BACKENDS = [
    "django.contrib.auth.backends.AllowAllUsersModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]


class InactiveUserMiddlewareTests(TestCase):
    """
    KeycloakTokenExpiryMiddleware must immediately log out and redirect any
    authenticated session whose user.is_active is False.
    """

    def setUp(self):
        self.client = Client()
        self.active_user = User.objects.create_user(
            email="active@example.com", password="testpass123", is_active=True
        )
        self.inactive_user = User.objects.create_user(
            email="inactive@example.com", password="testpass123", is_active=False
        )

    def test_active_user_passes_through(self):
        self.client.force_login(self.active_user)
        response = self.client.get(reverse("home"))
        # Active user is redirected to dashboard, not kicked to login
        self.assertNotEqual(
            response.get("Location", ""), reverse("account_login")
        )

    @override_settings(AUTHENTICATION_BACKENDS=_ALLOW_ALL_BACKENDS)
    def test_inactive_user_is_logged_out_and_redirected(self):
        # AllowAllUsersModelBackend lets force_login work for inactive users
        self.client.force_login(
            self.inactive_user,
            backend="django.contrib.auth.backends.AllowAllUsersModelBackend",
        )
        self.assertIn("_auth_user_id", self.client.session)

        response = self.client.get(reverse("home"))

        self.assertEqual(response.status_code, 302)
        self.assertNotIn("_auth_user_id", self.client.session)

    @override_settings(AUTHENTICATION_BACKENDS=_ALLOW_ALL_BACKENDS)
    def test_inactive_user_blocked_on_protected_view(self):
        self.client.force_login(
            self.inactive_user,
            backend="django.contrib.auth.backends.AllowAllUsersModelBackend",
        )
        response = self.client.get(reverse("dashboard"))
        # Must be a redirect (kicked out), not allowed in
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_deactivated_user_cannot_access_dashboard(self):
        """End-to-end: user was active, admin deactivates, next request blocked."""
        self.client.force_login(self.active_user)
        # Admin deactivates the user via DB (bypasses object cache)
        User.objects.filter(pk=self.active_user.pk).update(is_active=False)
        response = self.client.get(reverse("dashboard"))
        # Django's ModelBackend already handles this — session returns AnonymousUser
        self.assertEqual(response.status_code, 302)
        self.assertNotEqual(response.get("Location", ""), reverse("dashboard"))


class PendingApprovalViewTests(TestCase):
    """
    The pending_approval view must handle all four session states correctly.
    """

    def setUp(self):
        self.client = Client()
        self.active_user = User.objects.create_user(
            email="active@example.com", password="testpass123", is_active=True
        )
        self.inactive_user = User.objects.create_user(
            email="inactive@example.com", password="testpass123", is_active=False
        )
        self.url = reverse("account_pending_approval")

    def test_unauthenticated_with_pending_flag_sees_page(self):
        session = self.client.session
        session["pending_approval"] = True
        session["pending_user_name"] = "Test User"
        session.save()

        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)

    def test_unauthenticated_without_pending_flag_redirects_home(self):
        response = self.client.get(self.url)
        self.assertRedirects(response, reverse("home"), fetch_redirect_response=False)

    def test_active_authenticated_user_redirected_to_home(self):
        self.client.force_login(self.active_user)
        response = self.client.get(self.url)
        self.assertRedirects(response, reverse("home"), fetch_redirect_response=False)

    @override_settings(AUTHENTICATION_BACKENDS=_ALLOW_ALL_BACKENDS)
    def test_inactive_authenticated_user_is_logged_out_and_sent_to_login(self):
        self.client.force_login(
            self.inactive_user,
            backend="django.contrib.auth.backends.AllowAllUsersModelBackend",
        )
        self.assertIn("_auth_user_id", self.client.session)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 302)
        self.assertNotIn("_auth_user_id", self.client.session)


class PrivacyRequestTests(TestCase):

    def setUp(self):
        from unittest.mock import patch
        self.user = User.objects.create_user(email="gdpr@example.com", password="testpass123", is_active=True)
        self.other = User.objects.create_user(email="other@example.com", password="testpass123", is_active=True)
        self.client.force_login(self.user)
        patcher = patch("accounts.services.privacy_requests.async_task")
        self.async_task = patcher.start()
        self.addCleanup(patcher.stop)

    def _submit(self, kind, message=""):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("create_privacy_request"), {"kind": kind, "message": message})

    def test_submit_creates_pending_request_and_queues_emails(self):
        from accounts.models import PrivacyRequest
        response = self._submit("deletion", "please")
        self.assertRedirects(response, f"{reverse('profile')}?tab=privacy", fetch_redirect_response=False)
        pr = PrivacyRequest.objects.get(user=self.user)
        self.assertEqual((pr.kind, pr.status, pr.email, pr.message), ("deletion", "pending", self.user.email, "please"))
        self.assertEqual(self.async_task.call_args[0][0], "accounts.tasks.send_privacy_request_emails")

    def test_double_submit_is_idempotent(self):
        from accounts.models import PrivacyRequest
        self._submit("deletion")
        self._submit("deletion")
        self.assertEqual(PrivacyRequest.objects.filter(user=self.user, kind="deletion").count(), 1)
        self.assertEqual(self.async_task.call_count, 1)

    def test_unknown_kind_is_rejected(self):
        from accounts.models import PrivacyRequest
        self._submit("export")
        self.assertFalse(PrivacyRequest.objects.exists())

    def test_user_cannot_cancel_someone_elses_request(self):
        from accounts.models import PrivacyRequest
        pr = PrivacyRequest.objects.create(user=self.other, email=self.other.email, kind="deletion")
        self.client.post(reverse("cancel_privacy_request", args=[pr.pk]))
        pr.refresh_from_db()
        self.assertEqual(pr.status, "pending")

    def test_user_can_cancel_own_pending_request(self):
        from accounts.models import PrivacyRequest
        pr = PrivacyRequest.objects.create(user=self.user, email=self.user.email, kind="deletion")
        self.client.post(reverse("cancel_privacy_request", args=[pr.pk]))
        pr.refresh_from_db()
        self.assertEqual(pr.status, "cancelled")

    def test_approve_schedules_deletion_and_notifies_user_once(self):
        import datetime
        from django.utils import timezone
        from accounts.models import Notification, PrivacyRequest
        from accounts.services.privacy_requests import approve_privacy_request, reject_privacy_request
        pr = PrivacyRequest.objects.create(user=self.user, email=self.user.email, kind="deletion")
        with self.captureOnCommitCallbacks(execute=True):
            self.assertTrue(approve_privacy_request(pr, self.other))
        self.assertFalse(approve_privacy_request(pr, self.other))
        self.assertFalse(reject_privacy_request(pr, self.other))
        pr.refresh_from_db()
        self.assertEqual(pr.status, "approved")
        self.assertEqual(pr.scheduled_for, timezone.localdate() + datetime.timedelta(days=2))
        self.assertEqual(Notification.objects.filter(recipient=self.user).count(), 1)
        self.assertEqual(self.async_task.call_args[0][0], "accounts.tasks.send_privacy_request_approved_email")

    def test_user_can_cancel_approved_request_and_admins_are_told(self):
        from accounts.models import PrivacyRequest
        pr = PrivacyRequest.objects.create(user=self.user, email=self.user.email, kind="deletion", status="approved")
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("cancel_privacy_request", args=[pr.pk]))
        pr.refresh_from_db()
        self.assertEqual(pr.status, "cancelled")
        self.assertEqual(self.async_task.call_args[0][0], "accounts.tasks.send_privacy_request_cancelled_email")

    def test_cannot_submit_while_a_request_is_approved(self):
        from accounts.models import PrivacyRequest
        PrivacyRequest.objects.create(user=self.user, email=self.user.email, kind="deletion", status="approved")
        self._submit("deletion")
        self.assertEqual(PrivacyRequest.objects.filter(user=self.user).count(), 1)
        self.async_task.assert_not_called()

    def test_profile_privacy_tab_renders(self):
        response = self.client.get(f"{reverse('profile')}?tab=privacy")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="tab-privacy"')
        self.assertContains(response, 'id="privacyDeletionModal"')


class PersonalDataExportTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(email="me@example.com", password="testpass123", is_active=True, first_name="ann")
        self.other = User.objects.create_user(email="someone@example.com", password="testpass123", is_active=True)
        self.client.force_login(self.user)

    def _download(self):
        import io, json, zipfile
        response = self.client.get(reverse("download_personal_data"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/zip")
        self.assertIn("attachment;", response["Content-Disposition"])
        archive = zipfile.ZipFile(io.BytesIO(response.content))
        return json.loads(archive.read("personal_data.json"))

    def test_export_contains_own_account_data(self):
        from projects.models import Project
        Project.objects.create(name="Mine", creator=self.user)
        Project.objects.create(name="Theirs", creator=self.other)
        data = self._download()
        self.assertEqual(data["account"]["email"], "me@example.com")
        self.assertEqual(data["account"]["first_name"], "Ann")
        self.assertEqual([p["name"] for p in data["projects_created"]], ["Mine"])

    def test_export_contains_own_digital_twin_runs(self):
        from digitaltwins.models import DtRun
        DtRun.objects.create(user=self.user, twin_slug="ciemat", operation="forecast", inputs={"days": 3}, status="completed")
        DtRun.objects.create(user=self.other, twin_slug="engreen", operation="run", status="failed")
        data = self._download()
        self.assertEqual([(r["twin_slug"], r["inputs"]) for r in data["digital_twin_runs"]], [("ciemat", {"days": 3})])

    def test_export_never_contains_full_card_number_or_cvv(self):
        from billing.models import PaymentMethod
        PaymentMethod.objects.create(user=self.user, card_number="4111111111111111", cvv="123", cardholder_name="Ann")
        raw = json.dumps(self._download())
        self.assertIn('"card_last4": "1111"', raw)
        self.assertNotIn("4111111111111111", raw)
        self.assertNotIn('"123"', raw)

    def test_export_includes_readable_html_copy(self):
        import io, zipfile
        from projects.models import Project
        Project.objects.create(name="<script>Mine</script>", creator=self.user)
        response = self.client.get(reverse("download_personal_data"))
        html = zipfile.ZipFile(io.BytesIO(response.content)).read("personal_data.html").decode()
        self.assertIn("Projects you created", html)
        self.assertIn("&lt;script&gt;Mine&lt;/script&gt;", html)
        self.assertNotIn("<script>", html)

    def test_export_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse("download_personal_data"))
        self.assertEqual(response.status_code, 302)


class AccountDeletionTests(TestCase):

    def setUp(self):
        import datetime
        from unittest.mock import patch
        from allauth.socialaccount.models import SocialAccount
        from django.utils import timezone
        from accounts.models import PrivacyRequest
        self.admin = User.objects.create_superuser(email="admin@example.com", password="testpass123")
        self.user = User.objects.create_user(email="leaving@example.com", password="testpass123", is_active=True)
        SocialAccount.objects.create(user=self.user, provider="keycloak", uid="kc-leaving")
        self.today = timezone.localdate()
        self.pr = PrivacyRequest.objects.create(
            user=self.user, email=self.user.email, kind="deletion", status="approved", scheduled_for=self.today,
        )
        self.tomorrow = self.today + datetime.timedelta(days=1)

        patcher = patch("accounts.services.privacy_requests.async_task")
        self.async_task = patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch("accounts.services.privacy_requests.KeycloakUserSyncClient")
        self.keycloak = patcher.start().return_value
        self.keycloak.delete_user.return_value = {"success": True}
        self.addCleanup(patcher.stop)

    def _delete(self):
        from accounts.services.privacy_requests import delete_account
        with self.captureOnCommitCallbacks(execute=True):
            delete_account(self.pr, self.admin)

    def test_deletes_django_and_keycloak_user_and_emails_them(self):
        self._delete()
        self.assertFalse(User.objects.filter(email="leaving@example.com").exists())
        self.keycloak.delete_user.assert_called_once_with("kc-leaving")
        self.pr.refresh_from_db()
        self.assertEqual((self.pr.status, self.pr.user, self.pr.email), ("completed", None, "leaving@example.com"))
        self.assertEqual(self.async_task.call_args[0][0], "accounts.tasks.send_account_deleted_email")

    def test_keycloak_failure_rolls_back_the_django_delete(self):
        from accounts.services.privacy_requests import AccountDeletionError
        self.keycloak.delete_user.return_value = {"error": "Failed."}
        with self.assertRaises(AccountDeletionError):
            self._delete()
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())
        self.pr.refresh_from_db()
        self.assertEqual(self.pr.status, "approved")
        self.async_task.assert_not_called()

    def test_keycloak_auth_failure_deletes_nothing(self):
        from accounts.services.privacy_requests import AccountDeletionError
        self.keycloak.token = None
        with self.assertRaises(AccountDeletionError):
            self._delete()
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())
        self.keycloak.delete_user.assert_not_called()

    def test_team_member_who_joined_first_becomes_admin(self):
        import datetime
        from django.utils import timezone
        from accounts.models import Notification, Profile, Team
        team = Team.objects.create(name="Grid")
        now = timezone.now()
        Profile.objects.filter(user=self.user).update(team=team, team_role="admin", team_joined_at=now - datetime.timedelta(days=30))
        first, later = (User.objects.create_user(email=f"{n}@example.com", password="testpass123") for n in ("first", "later"))
        Profile.objects.filter(user=later).update(team=team, team_role="member", team_joined_at=now - datetime.timedelta(days=1))
        Profile.objects.filter(user=first).update(team=team, team_role="member", team_joined_at=now - datetime.timedelta(days=10))
        self._delete()
        self.assertEqual(Profile.objects.get(user=first).team_role, "admin")
        self.assertEqual(Profile.objects.get(user=later).team_role, "member")
        self.assertTrue(Notification.objects.filter(recipient=first, message__contains="admin of the team Grid").exists())

    def test_team_left_with_no_members_is_deleted(self):
        from django.utils import timezone
        from accounts.models import Profile, Team, TeamInvite
        team = Team.objects.create(name="Solo")
        Profile.objects.filter(user=self.user).update(team=team, team_role="admin", team_joined_at=timezone.now())
        TeamInvite.objects.create(team=team, email="pending@example.com", invited_by=self.user, expires_at=timezone.now())
        self._delete()
        self.assertFalse(Team.objects.filter(pk=team.pk).exists())
        self.assertFalse(TeamInvite.objects.exists())

    def test_team_with_members_is_kept(self):
        from django.utils import timezone
        from accounts.models import Profile, Team
        team = Team.objects.create(name="Grid")
        Profile.objects.filter(user=self.user).update(team=team, team_role="admin", team_joined_at=timezone.now())
        member = User.objects.create_user(email="member@example.com", password="testpass123")
        Profile.objects.filter(user=member).update(team=team, team_role="member", team_joined_at=timezone.now())
        self._delete()
        self.assertTrue(Team.objects.filter(pk=team.pk).exists())

    def test_invites_received_are_deleted(self):
        from accounts.models import Team, TeamInvite
        from django.utils import timezone
        team = Team.objects.create(name="Grid")
        for email in ("LEAVING@example.com", "stays@example.com"):
            TeamInvite.objects.create(team=team, email=email, invited_by=self.admin, expires_at=timezone.now())
        self._delete()
        self.assertEqual(list(TeamInvite.objects.values_list("email", flat=True)), ["stays@example.com"])

    def test_admin_save_does_not_undo_a_cancel(self):
        from accounts.admin import PrivacyRequestAdmin
        from accounts.models import PrivacyRequest
        from django.contrib.admin.sites import site
        stale = PrivacyRequest.objects.get(pk=self.pr.pk)
        PrivacyRequest.objects.filter(pk=self.pr.pk).update(status="cancelled")
        stale.admin_note = "Noted"
        PrivacyRequestAdmin(PrivacyRequest, site).save_model(None, stale, None, True)
        self.pr.refresh_from_db()
        self.assertEqual((self.pr.status, self.pr.admin_note), ("cancelled", "Noted"))

    def test_user_with_open_request_cannot_be_deleted_from_users_admin(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("admin:accounts_user_delete", args=[self.user.pk]), {"post": "yes"})
        self.assertEqual(response.status_code, 403)
        self.client.post(reverse("admin:accounts_user_changelist"), {
            "action": "delete_selected", "_selected_action": [self.user.pk], "post": "yes",
        })
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())

    def test_privacy_requests_cannot_be_deleted_in_admin(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("admin:accounts_privacyrequest_delete", args=[self.pr.pk]), {"post": "yes"})
        self.assertEqual(response.status_code, 403)

    def test_not_before_the_scheduled_day(self):
        from accounts.services.privacy_requests import AccountDeletionError
        self.pr.scheduled_for = self.tomorrow
        self.pr.save()
        with self.assertRaises(AccountDeletionError):
            self._delete()
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())
        self.keycloak.delete_user.assert_not_called()

    def test_not_after_the_user_cancelled(self):
        from accounts.services.privacy_requests import AccountDeletionError, cancel_privacy_request
        self.assertTrue(cancel_privacy_request(self.user, self.pr.pk))
        with self.assertRaises(AccountDeletionError):
            self._delete()
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())

    def test_admin_approve_button_saves_the_note_first(self):
        self.pr.status = "pending"
        self.pr.scheduled_for = None
        self.pr.save()
        self.client.force_login(self.admin)
        url = reverse("admin:accounts_privacyrequest_change", args=[self.pr.pk])
        response = self.client.post(url, {"admin_note": "See you", "_approve": "1"})
        self.assertRedirects(response, url, fetch_redirect_response=False)
        self.pr.refresh_from_db()
        self.assertEqual((self.pr.status, self.pr.admin_note), ("approved", "See you"))

    def test_admin_delete_button(self):
        self.client.force_login(self.admin)
        url = reverse("admin:accounts_privacyrequest_change", args=[self.pr.pk])
        self.assertContains(self.client.get(url), 'name="_delete_account"')
        self.client.post(url, {"admin_note": "", "_delete_account": "1"})
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())

    @override_settings(ADMINS=[("Admin", "admins@example.com")])
    def test_reminder_lists_only_deletions_due_today(self):
        from django.core import mail
        from accounts.models import PrivacyRequest
        from accounts.tasks import remind_admins_of_due_deletions
        other = User.objects.create_user(email="later@example.com", password="testpass123")
        PrivacyRequest.objects.create(user=other, email=other.email, kind="deletion", status="approved", scheduled_for=self.tomorrow)
        remind_admins_of_due_deletions()
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("leaving@example.com", mail.outbox[0].body)
        self.assertNotIn("later@example.com", mail.outbox[0].body)


class NotificationsTests(TestCase):

    def setUp(self):
        from accounts.models import Notification
        self.user = User.objects.create_user(email="notified@example.com", password="testpass123", is_active=True)
        self.other = User.objects.create_user(email="other@example.com", password="testpass123", is_active=True)
        self.read = Notification.objects.create(recipient=self.user, message="Old news", url="/datasets/", is_read=True)
        self.unread = Notification.objects.create(recipient=self.user, message="Fresh news", url="")
        Notification.objects.create(recipient=self.other, message="Not yours")
        self.client.force_login(self.user)

    def test_page_lists_read_and_unread_of_the_user_only(self):
        response = self.client.get(reverse("notifications"))
        self.assertContains(response, "Old news")
        self.assertContains(response, "Fresh news")
        self.assertNotContains(response, "Not yours")

    def test_unread_filter_hides_read_ones(self):
        response = self.client.get(reverse("notifications"), {"filter": "unread"})
        self.assertContains(response, "Fresh news")
        self.assertNotContains(response, "Old news")

    def test_mark_all_read_only_touches_the_user(self):
        from accounts.models import Notification
        response = self.client.post(reverse("mark_all_notifications_read"), {"next": "https://evil.example.com/"})
        self.assertRedirects(response, reverse("notifications"), fetch_redirect_response=False)
        self.assertFalse(Notification.objects.filter(recipient=self.user, is_read=False).exists())
        self.assertTrue(Notification.objects.filter(recipient=self.other, is_read=False).exists())

    def test_read_without_url_goes_to_notifications_page(self):
        response = self.client.post(reverse("read_notification", args=[self.unread.id]), HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(response.json()["url"], reverse("notifications"))

    def test_bell_counts_only_real_unread_notifications(self):
        # The user has no team and an empty profile; those used to be added to the bell as reminders.
        response = self.client.get(reverse("notifications"))
        self.assertEqual(response.context["header_notifications_count"], 1)
        self.assertEqual([n["message"] for n in response.context["header_notifications"]], ["Fresh news"])

    def test_set_read_toggles_both_ways_and_stays_on_the_page(self):
        url = reverse("set_notification_read", args=[self.read.id])
        response = self.client.post(url, {"is_read": "0", "next": reverse("notifications") + "?filter=all"})
        self.assertRedirects(response, reverse("notifications") + "?filter=all", fetch_redirect_response=False)
        self.read.refresh_from_db()
        self.assertFalse(self.read.is_read)
        self.client.post(url, {"is_read": "1"})
        self.read.refresh_from_db()
        self.assertTrue(self.read.is_read)

    def test_set_read_on_someone_elses_notification_is_404(self):
        from accounts.models import Notification
        theirs = Notification.objects.get(recipient=self.other)
        response = self.client.post(reverse("set_notification_read", args=[theirs.id]), {"is_read": "1"})
        self.assertEqual(response.status_code, 404)

    def test_page_groups_notifications_by_day(self):
        from datetime import timedelta
        from django.utils import timezone
        from accounts.models import Notification
        Notification.objects.filter(pk=self.read.pk).update(created_at=timezone.now() - timedelta(days=1))
        response = self.client.get(reverse("notifications"))
        self.assertEqual([d["label"] for d in response.context["notification_days"]], ["Today", "Yesterday"])

    def test_pagination_shows_numbered_pages_with_ellipsis(self):
        from accounts.models import Notification
        Notification.objects.bulk_create(Notification(recipient=self.user, message=f"n{i}") for i in range(200))
        response = self.client.get(reverse("notifications"), {"page": 6})
        self.assertEqual(list(response.context["page_range"]), [1, "…", 5, 6, 7, "…", 11])
        self.assertContains(response, 'href="?filter=all&page=11"')

    def test_set_read_rejects_a_missing_or_unknown_value(self):
        url = reverse("set_notification_read", args=[self.read.id])
        for data in ({}, {"is_read": "yes"}):
            self.assertEqual(self.client.post(url, data).status_code, 400)
        self.read.refresh_from_db()
        self.assertTrue(self.read.is_read)

    def test_header_exposes_limit_and_render_time_for_the_poll(self):
        from accounts.models import Notification
        response = self.client.get(reverse("notifications"))
        self.assertEqual(response.context["header_notifications_limit"], Notification.DROPDOWN_LIMIT)
        self.assertGreater(response.context["header_notifications_rendered_at_ms"], 0)

    def test_ago_filter_says_just_now_under_a_minute(self):
        from datetime import timedelta
        from django.utils import timezone
        from accounts.templatetags.notification_tags import ago
        self.assertEqual(ago(timezone.now() - timedelta(seconds=10)), "just now")
        self.assertEqual(ago(timezone.now() - timedelta(minutes=5)), "5 minutes ago")


class AdminLogAnonymisationTests(TestCase):
    def test_deleting_a_user_removes_their_email_from_the_admin_log(self):
        admin = User.objects.create_user(email="admin@example.com", password="pw")
        user = User.objects.create_user(email="leaving@example.com", password="pw")
        user_type = ContentType.objects.get_for_model(User)
        for target, action in ((user, CHANGE), (user, DELETION), (admin, CHANGE)):
            LogEntry.objects.create(
                user=admin, content_type=user_type, object_id=str(target.pk),
                object_repr=str(target), action_flag=action,
            )
        user_pk = user.pk
        user.delete()
        self.assertEqual(
            sorted(LogEntry.objects.values_list("object_repr", flat=True)),
            ["Deleted user #%s" % user_pk] * 2 + ["admin@example.com"],
        )


class PreapprovedEmailSignupTests(TestCase):
    """KeycloakApprovalAdapter.save_user: listed + verified emails skip approval."""

    def setUp(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from allauth.core.exceptions import ImmediateHttpResponse
        from django.contrib.sessions.backends.db import SessionStore
        from django.test import RequestFactory
        from accounts.adapter import KeycloakApprovalAdapter
        from accounts.models import PreapprovedEmail

        PreapprovedEmail.objects.create(email="Tester@Example.com")
        self.SimpleNamespace = SimpleNamespace
        self.ImmediateHttpResponse = ImmediateHttpResponse
        self.adapter = KeycloakApprovalAdapter()
        self.request = RequestFactory().get("/")
        self.request.session = SessionStore()
        mail_patcher = patch("accounts.adapter.mail_admins")
        self.mail_admins = mail_patcher.start()
        self.addCleanup(mail_patcher.stop)
        # super().save_user() persists the user; simulate it so the test needs no Keycloak data
        save_patcher = patch(
            "allauth.socialaccount.adapter.DefaultSocialAccountAdapter.save_user",
            side_effect=lambda request, sociallogin, form=None: User.objects.create_user(email=sociallogin.user.email, password=None),
        )
        save_patcher.start()
        self.addCleanup(save_patcher.stop)

    def sign_up(self, email, verified=True):
        sociallogin = self.SimpleNamespace(
            user=User(email=email),
            email_addresses=[self.SimpleNamespace(email=email, verified=verified)],
        )
        return self.adapter.save_user(self.request, sociallogin)

    def test_listed_verified_email_is_active_right_away(self):
        user = self.sign_up("tester@example.com")
        self.assertTrue(User.objects.get(pk=user.pk).is_active)
        self.assertIn("pre-approved", self.mail_admins.call_args.kwargs["subject"])

    def test_match_ignores_case(self):
        user = self.sign_up("TESTER@example.COM")
        self.assertTrue(User.objects.get(pk=user.pk).is_active)

    def test_unverified_email_still_needs_approval(self):
        with self.assertRaises(self.ImmediateHttpResponse):
            self.sign_up("tester@example.com", verified=False)
        self.assertFalse(User.objects.get(email="tester@example.com").is_active)
        self.assertIn("pending approval", self.mail_admins.call_args.kwargs["subject"])

    def test_unlisted_email_still_needs_approval(self):
        with self.assertRaises(self.ImmediateHttpResponse):
            self.sign_up("stranger@example.com")
        self.assertFalse(User.objects.get(email="stranger@example.com").is_active)
        self.assertTrue(self.request.session["pending_approval"])


class PreapprovedEmailAdminTests(TestCase):

    def setUp(self):
        from accounts.models import PreapprovedEmail
        self.PreapprovedEmail = PreapprovedEmail
        self.admin = User.objects.create_superuser(email="root@example.com", password="pw")
        self.client.force_login(self.admin)
        self.url = reverse("admin:accounts_preapprovedemail_add_several")

    def test_adds_pasted_emails_once_each(self):
        self.PreapprovedEmail.objects.create(email="old@example.com")
        response = self.client.post(self.url, {
            "emails": "A@example.com, b@example.com;\nold@example.com\n a@example.com ",
            "note": "Beta",
        })
        self.assertRedirects(response, reverse("admin:accounts_preapprovedemail_changelist"))
        self.assertCountEqual(
            self.PreapprovedEmail.objects.filter(note="Beta").values_list("email", "added_by"),
            [("a@example.com", self.admin.pk), ("b@example.com", self.admin.pk)],
        )

    def test_an_invalid_email_adds_nothing(self):
        response = self.client.post(self.url, {"emails": "good@example.com\nnot-an-email"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "not-an-email")
        self.assertFalse(self.PreapprovedEmail.objects.exists())

    def test_changelist_links_to_add_several(self):
        response = self.client.get(reverse("admin:accounts_preapprovedemail_changelist"))
        self.assertContains(response, self.url)

    def test_single_add_rejects_a_duplicate_in_other_case(self):
        self.PreapprovedEmail.objects.create(email="dup@example.com")
        response = self.client.post(reverse("admin:accounts_preapprovedemail_add"), {"email": "DUP@example.com", "note": ""})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "already exists")
        self.assertEqual(self.PreapprovedEmail.objects.count(), 1)


class PreapprovedEmailUserDeletionTests(TestCase):

    def test_deleting_the_account_removes_its_email_from_the_list(self):
        from accounts.models import PreapprovedEmail
        PreapprovedEmail.objects.create(email="leaving@example.com")
        PreapprovedEmail.objects.create(email="staying@example.com")
        User.objects.create_user(email="Leaving@example.com", password="pw").delete()
        self.assertEqual(list(PreapprovedEmail.objects.values_list("email", flat=True)), ["staying@example.com"])


class LocalAccountPagesClosedTests(TestCase):
    """Sign-in, sign-up and every password or email change happen in Keycloak only:
    allauth's local pages would create or change a Django login that skips Keycloak,
    its 2FA and the admin approval."""

    # allauth's local pages, as allauth.urls would serve them
    CLOSED_PATHS = [
        "/accounts/login/",
        "/accounts/signup/",
        "/accounts/password/reset/",
        "/accounts/password/reset/done/",
        "/accounts/password/reset/key/1-abc123/",
        "/accounts/password/reset/key/done/",
        "/accounts/password/change/",
        "/accounts/password/set/",
        "/accounts/email/",
        "/accounts/confirm-email/",
        "/accounts/confirm-email/abc123/",
        "/accounts/reauthenticate/",
        "/accounts/login/code/confirm/",
        "/accounts/3rdparty/",
        "/accounts/social/connections/",
        "/accounts/social/signup/",
    ]

    def setUp(self):
        self.keycloak_login = reverse("openid_connect_login", kwargs={"provider_id": "keycloak"})

    def _assert_closed(self, path, method="get"):
        response = getattr(self.client, method)(path)
        if response.status_code != 404:
            self.assertRedirects(response, self.keycloak_login, fetch_redirect_response=False,
                                 msg_prefix=f"{method.upper()} {path}")

    def test_local_pages_are_closed_when_signed_out(self):
        for path in self.CLOSED_PATHS:
            with self.subTest(path=path):
                self._assert_closed(path)
                self._assert_closed(path, "post")

    def test_local_pages_are_closed_when_signed_in(self):
        self.client.force_login(User.objects.create_user(email="member@example.com", password=None))
        for path in self.CLOSED_PATHS:
            with self.subTest(path=path):
                self._assert_closed(path)
                self._assert_closed(path, "post")

    def test_signed_in_user_cannot_add_an_email_or_set_a_password(self):
        from allauth.account.models import EmailAddress
        user = User.objects.create_user(email="member@example.com", password=None)
        self.client.force_login(user)
        self.client.post("/accounts/email/", {"action_add": "", "email": "other@example.com"})
        self.client.post("/accounts/password/set/", {"password1": "S0me-long-pass!", "password2": "S0me-long-pass!"})
        user.refresh_from_db()
        self.assertFalse(EmailAddress.objects.filter(email="other@example.com").exists())
        self.assertFalse(user.has_usable_password())

    def test_keycloak_urls_are_unchanged(self):
        # The callback URL is registered in the Keycloak client; it must not move
        self.assertEqual(self.keycloak_login, "/accounts/oidc/keycloak/login/")
        self.assertEqual(reverse("openid_connect_callback", kwargs={"provider_id": "keycloak"}),
                         "/accounts/oidc/keycloak/login/callback/")

    def test_names_allauth_reverses_still_resolve(self):
        for name in ["account_login", "account_signup", "account_inactive", "account_email_verification_sent",
                     "socialaccount_signup", "socialaccount_login_cancelled", "socialaccount_login_error",
                     "socialaccount_connections", "account_logout", "login"]:
            with self.subTest(name=name):
                reverse(name)

    def test_signup_page_redirects_to_keycloak(self):
        response = self.client.get("/accounts/signup/")
        self.assertRedirects(response, self.keycloak_login, fetch_redirect_response=False)

    def test_signup_post_creates_no_user(self):
        self.client.post("/accounts/signup/", {
            "username": "intruder", "email": "intruder@example.com", "password1": "S0me-long-pass!", "password2": "S0me-long-pass!",
        })
        self.assertFalse(User.objects.filter(email="intruder@example.com").exists())
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_password_reset_page_redirects_to_keycloak(self):
        response = self.client.get("/accounts/password/reset/")
        self.assertRedirects(response, self.keycloak_login, fetch_redirect_response=False)

    def test_password_reset_post_sends_no_email(self):
        from django.core import mail
        User.objects.create_user(email="member@example.com", password=None)
        self.client.post("/accounts/password/reset/", {"email": "member@example.com"})
        self.assertEqual(len(mail.outbox), 0)

    def test_local_signup_is_closed_but_keycloak_signup_stays_open(self):
        from django.test import RequestFactory
        from allauth.account.adapter import get_adapter
        from accounts.adapter import KeycloakApprovalAdapter
        request = RequestFactory().get("/")
        self.assertFalse(get_adapter(request).is_open_for_signup(request))
        self.assertTrue(KeycloakApprovalAdapter(request).is_open_for_signup(request, sociallogin=None))


class KeycloakLoginErrorTests(TestCase):
    """A failed Keycloak callback is retried once with a fresh sign-in; a second failure in the
    retry window shows our error page instead of a redirect loop."""

    CALLBACK = "/accounts/oidc/keycloak/login/callback/"

    def setUp(self):
        self.keycloak_login = reverse("openid_connect_login", kwargs={"provider_id": "keycloak"})

    def _lost_state_callback(self):
        # A state the session never stored, as after an expired session or another browser
        with self.assertLogs("accounts.adapter", level="WARNING") as logs:
            response = self.client.get(self.CALLBACK, {"state": "unknown", "code": "abc"})
        self.assertIn("state_lost=True", logs.output[0])
        return response

    def test_lost_state_restarts_the_sign_in(self):
        response = self._lost_state_callback()
        self.assertRedirects(response, self.keycloak_login, fetch_redirect_response=False)

    def test_second_failure_shows_our_error_page_not_a_loop(self):
        self._lost_state_callback()
        response = self._lost_state_callback()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "We could not sign you in")
        self.assertNotContains(response, "Third-Party Login Failure")

    def test_retry_is_allowed_again_after_the_window(self):
        from accounts.adapter import LOGIN_RETRY_SESSION_KEY, LOGIN_RETRY_WINDOW_SECONDS
        import time
        self._lost_state_callback()
        session = self.client.session
        session[LOGIN_RETRY_SESSION_KEY] = time.time() - LOGIN_RETRY_WINDOW_SECONDS - 1
        session.save()
        response = self._lost_state_callback()
        self.assertRedirects(response, self.keycloak_login, fetch_redirect_response=False)

    def test_cancel_in_keycloak_shows_the_cancelled_page_without_a_retry(self):
        from accounts.adapter import LOGIN_RETRY_SESSION_KEY
        from allauth.socialaccount.internal import statekit
        # A real state, so the callback reaches Keycloak's error and not the lost-state path
        session = self.client.session
        request = RequestFactory().get("/")
        request.session = session
        state_id = statekit.stash_state(request, {"process": "login"})
        session.save()
        with self.assertLogs("accounts.adapter", level="WARNING") as logs:
            response = self.client.get(self.CALLBACK, {"state": state_id, "error": "access_denied"})
        self.assertIn("keycloak_error='access_denied'", logs.output[0])
        self.assertRedirects(response, reverse("socialaccount_login_cancelled"), fetch_redirect_response=False)
        self.assertNotIn(LOGIN_RETRY_SESSION_KEY, self.client.session)

    def test_signed_in_user_goes_home_instead_of_signing_in_again(self):
        # e.g. the callback reloaded after a successful sign-in
        self.client.force_login(User.objects.create_user(email="member@example.com", password=None))
        response = self._lost_state_callback()
        self.assertRedirects(response, "/", fetch_redirect_response=False)


class AllauthPagesUseOurTemplatesTests(TestCase):
    """allauth's unstyled pages are replaced by core/templates overrides."""

    def test_error_page(self):
        response = self.client.get("/accounts/3rdparty/login/error/")
        self.assertContains(response, "We could not sign you in")
        self.assertNotContains(response, "Change Email")

    def test_cancelled_page(self):
        response = self.client.get("/accounts/3rdparty/login/cancelled/")
        self.assertContains(response, "Sign-in cancelled")
        self.assertNotContains(response, "Change Email")

    def test_inactive_page(self):
        response = self.client.get("/accounts/inactive/")
        self.assertContains(response, "Your account is not active")
        self.assertNotContains(response, "Change Email")

    def test_social_signup_shows_a_message_and_post_creates_no_user(self):
        response = self.client.get("/accounts/3rdparty/signup/")
        self.assertContains(response, "We could not set up your account")
        self.assertNotContains(response, "<form", html=False)
        response = self.client.post("/accounts/3rdparty/signup/", {"email": "intruder@example.com"})
        self.assertContains(response, "We could not set up your account")
        self.assertFalse(User.objects.filter(email="intruder@example.com").exists())


class TermsAcceptanceTests(TestCase):
    """Sign-up acceptance copied from Keycloak, and later Terms accepted on the Datasets page."""

    ACCEPTED = datetime.datetime(2026, 12, 18, 10, 0, tzinfo=datetime.timezone.utc)

    def signup_claims(self, created=None, *, checkbox='true'):
        created = created or self.ACCEPTED
        claims = {'created_timestamp': int(created.timestamp() * 1000)}
        if checkbox is not None:
            claims['terms_accepted'] = checkbox
        return {'userinfo': claims}

    def sign_in(self, user, extra_data, *, is_existing=True):
        from types import SimpleNamespace
        from accounts.adapter import KeycloakApprovalAdapter

        login = SimpleNamespace(user=user, is_existing=is_existing, account=SimpleNamespace(extra_data=extra_data))
        KeycloakApprovalAdapter()._record_terms_acceptance(login)

    def test_signup_checkbox_counts_from_the_account_creation_time(self):
        from accounts.adapter import terms_accepted_at_from

        self.assertEqual(terms_accepted_at_from(self.signup_claims()), self.ACCEPTED)
        id_token = {'id_token': {'terms_accepted': ['true'], 'created_timestamp': int(self.ACCEPTED.timestamp() * 1000)}}
        self.assertEqual(terms_accepted_at_from(id_token), self.ACCEPTED)

    def test_account_made_without_the_signup_form_has_no_acceptance(self):
        from accounts.adapter import terms_accepted_at_from

        self.assertIsNone(terms_accepted_at_from(self.signup_claims(checkbox=None)))
        # The attribute the removed Keycloak Terms page wrote is user-editable: never read
        self.assertIsNone(terms_accepted_at_from({'userinfo': {'terms_and_conditions': '9999999999'}}))

    def test_missing_or_unreadable_claim_gives_none(self):
        from accounts.adapter import terms_accepted_at_from

        self.assertIsNone(terms_accepted_at_from({'userinfo': {}}))
        self.assertIsNone(terms_accepted_at_from(None))
        with self.assertLogs('accounts.adapter', 'WARNING'):
            self.assertIsNone(terms_accepted_at_from({'userinfo': {'terms_accepted': 'true', 'created_timestamp': 'x'}}))

    def test_existing_user_is_saved_and_keeps_the_value_when_the_claim_is_missing(self):
        user = User.objects.create_user(email='signin@example.com', password=None)
        self.sign_in(user, self.signup_claims())
        user.refresh_from_db()
        self.assertEqual(user.terms_accepted_at, self.ACCEPTED)

        self.sign_in(user, {'userinfo': {}})
        user.refresh_from_db()
        self.assertEqual(user.terms_accepted_at, self.ACCEPTED)

    def test_sign_in_never_replaces_a_later_acceptance_on_the_datasets_page(self):
        later = self.ACCEPTED + datetime.timedelta(days=200)
        user = User.objects.create_user(email='later@example.com', password=None, terms_accepted_at=later)
        self.sign_in(user, self.signup_claims())
        user.refresh_from_db()
        self.assertEqual(user.terms_accepted_at, later)

    def test_new_user_gets_the_value_without_an_early_save(self):
        # save_user() saves the account later; an early save would skip the approval flow
        user = User(email='new@example.com')
        self.sign_in(user, self.signup_claims(), is_existing=False)
        self.assertEqual(user.terms_accepted_at, self.ACCEPTED)
        self.assertIsNone(user.pk)

    @override_settings(TERMS_EFFECTIVE_DATE=ACCEPTED)
    def test_has_accepted_current_terms_compares_the_moment(self):
        user = User(email='x@example.com', terms_accepted_at=self.ACCEPTED)
        self.assertTrue(user.has_accepted_current_terms)
        user.terms_accepted_at = self.ACCEPTED - datetime.timedelta(minutes=1)
        self.assertFalse(user.has_accepted_current_terms)
        self.assertTrue(User(email='s@example.com', is_staff=True).has_accepted_current_terms)


@override_settings(TERMS_EFFECTIVE_DATE=datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc))
class AcceptTermsOnDatasetsPageTests(TestCase):
    OLD = datetime.datetime(2026, 6, 1, tzinfo=datetime.timezone.utc)

    def setUp(self):
        self.user = User.objects.create_user(email='old@example.com', password='pw', terms_accepted_at=self.OLD)
        self.client.force_login(self.user)

    def test_datasets_page_offers_the_terms_until_accepted(self):
        url = reverse('datasets_list')
        self.assertContains(self.client.get(url), reverse('accept_terms'))

        response = self.client.post(reverse('accept_terms'))
        self.assertRedirects(response, url, fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.has_accepted_current_terms)
        self.assertNotContains(self.client.get(url), reverse('accept_terms'))

    def test_repeated_submit_keeps_the_first_acceptance(self):
        self.client.post(reverse('accept_terms'))
        self.user.refresh_from_db()
        first = self.user.terms_accepted_at
        self.client.post(reverse('accept_terms'))
        self.user.refresh_from_db()
        self.assertEqual(self.user.terms_accepted_at, first)

    def test_get_changes_nothing(self):
        self.assertEqual(self.client.get(reverse('accept_terms')).status_code, 405)
        self.user.refresh_from_db()
        self.assertEqual(self.user.terms_accepted_at, self.OLD)

    @override_settings(TERMS_EFFECTIVE_DATE=datetime.datetime(2099, 1, 1, tzinfo=datetime.timezone.utc))
    def test_terms_not_yet_live_cannot_be_accepted(self):
        self.assertNotContains(self.client.get(reverse('datasets_list')), reverse('accept_terms'))
        self.client.post(reverse('accept_terms'))
        self.user.refresh_from_db()
        self.assertEqual(self.user.terms_accepted_at, self.OLD)

    @override_settings(TERMS_EFFECTIVE_DATE=None)
    def test_no_banner_without_an_effective_date(self):
        self.assertNotContains(self.client.get(reverse('datasets_list')), reverse('accept_terms'))
