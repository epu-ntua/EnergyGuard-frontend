"""The BER pilot dataset is shown only to users who accepted the current Terms of
Service in Keycloak (settings.TERMS_GATED_PILOTS / TERMS_EFFECTIVE_DATE)."""

import datetime
from decimal import Decimal

from django.test import TestCase, override_settings
from django.urls import reverse

from datasets.models import Dataset

from .tests_access_control import make_dataset, make_user

UTC = datetime.timezone.utc
EFFECTIVE = datetime.datetime(2026, 12, 18, 15, 0, tzinfo=UTC)


def pilot(partner, *, by_metadata=True):
    return Dataset.objects.create(
        name=f"{partner} Pilot Data" + ("" if by_metadata else " (by path)"),
        publisher=None, visibility=True,
        size_gb=Decimal("1.00"), bucket_name="energyguard-datasets",
        data_file=f"pilot_datasets/{partner}/{partner}.csv.gz",
        metadata={"pilot_partner": partner} if by_metadata else None,
    )


@override_settings(TERMS_GATED_PILOTS=("BER",), TERMS_EFFECTIVE_DATE=EFFECTIVE)
class TermsGatedDatasetTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.accepted = make_user("accepted@example.com", terms_accepted_at=EFFECTIVE)
        # Same day, before the new Terms went live: the old version
        cls.old_terms = make_user(
            "old@example.com", terms_accepted_at=datetime.datetime(2026, 12, 18, 9, 0, tzinfo=UTC),
        )
        cls.never = make_user("never@example.com")
        cls.staff = make_user("staff@example.com", is_staff=True)
        cls.ber = pilot("BER")
        cls.ber_by_path = pilot("BER", by_metadata=False)
        cls.rdn = pilot("RDN")
        # A user's own upload under a pilot-like name is never gated
        cls.upload = make_dataset("BER Pilot Data", cls.never, visibility=False)
        # Platform-owned data with metadata but no pilot_partner key (on the VM: uploads kept
        # after their publisher left). The missing key is SQL NULL, which a bare exclude() drops.
        cls.platform_plain = Dataset.objects.create(
            name="Riga Residential Buildings", publisher=None, visibility=True,
            size_gb=Decimal("1.00"), bucket_name="energyguard-datasets",
            data_file="user_x/riga/data.csv", metadata={"floors": ["count", "Number of floors"]},
        )
        cls.platform_no_metadata = Dataset.objects.create(
            name="No metadata", publisher=None, visibility=True,
            size_gb=Decimal("1.00"), bucket_name="energyguard-datasets", data_file="", metadata=None,
        )

    def test_user_who_accepted_the_current_terms_sees_ber(self):
        self.assertIn(self.ber, Dataset.objects.visible_to(self.accepted))
        self.assertIn(self.ber, Dataset.objects.published(self.accepted))
        self.assertTrue(self.ber.is_accessible_by(self.accepted))

    def test_others_do_not_see_ber(self):
        for user in (self.old_terms, self.never, None):
            with self.subTest(user=user):
                for dataset in (self.ber, self.ber_by_path):
                    self.assertNotIn(dataset, Dataset.objects.visible_to(user))
                    self.assertNotIn(dataset, Dataset.objects.published(user))
                    self.assertFalse(dataset.is_accessible_by(user))

    def test_staff_sees_ber(self):
        self.assertIn(self.ber, Dataset.objects.visible_to(self.staff))
        self.assertTrue(self.ber.is_accessible_by(self.staff))

    def test_other_pilots_and_own_uploads_are_not_gated(self):
        self.assertIn(self.rdn, Dataset.objects.published(self.never))
        self.assertIn(self.upload, Dataset.objects.visible_to(self.never))

    def test_platform_data_without_a_pilot_partner_is_not_gated(self):
        for user in (self.never, self.old_terms, None):
            with self.subTest(user=user):
                for dataset in (self.platform_plain, self.platform_no_metadata):
                    self.assertIn(dataset, Dataset.objects.published(user))
                    self.assertIn(dataset, Dataset.objects.visible_to(user))

    @override_settings(TERMS_EFFECTIVE_DATE=None)
    def test_without_an_effective_date_only_staff_sees_ber(self):
        self.assertNotIn(self.ber, Dataset.objects.visible_to(self.accepted))
        self.assertIn(self.ber, Dataset.objects.visible_to(self.staff))

    def test_details_page_is_not_found_without_the_terms(self):
        url = reverse("dataset_details", args=[self.ber.pk])
        self.client.force_login(self.old_terms)
        # Same answer as for a dataset that does not exist
        self.assertRedirects(self.client.get(url), reverse("home"), fetch_redirect_response=False)
        self.client.force_login(self.accepted)
        self.assertEqual(self.client.get(url).status_code, 200)

    def _listed_names(self, user):
        self.client.force_login(user)
        response = self.client.get(reverse("datasets_list_json"), {"scope": "public", "length": 100})
        return {row[0] for row in response.json()["data"]}

    def test_public_list_hides_ber_without_the_terms(self):
        self.assertNotIn(self.ber.name, self._listed_names(self.old_terms))
        self.assertIn(self.ber.name, self._listed_names(self.accepted))

    def test_dashboard_count_leaves_out_ber_without_the_terms(self):
        counts = {}
        for user in (self.old_terms, self.accepted):
            self.client.force_login(user)
            counts[user] = self.client.get(reverse("dashboard")).context["datasets_count"]
        # Both BER rows
        self.assertEqual(counts[self.accepted] - counts[self.old_terms], 2)

    @override_settings(TERMS_EFFECTIVE_DATE=datetime.datetime(2026, 1, 1, tzinfo=UTC))
    def test_banner_names_the_restricted_datasets_as_listed(self):
        self.client.force_login(self.never)
        response = self.client.get(reverse("datasets_list"))
        self.assertEqual(
            sorted(response.context["terms_gated_names"]), sorted([self.ber.name, self.ber_by_path.name]),
        )
        self.assertContains(response, f"<strong>{self.ber.name}</strong>", html=False)
