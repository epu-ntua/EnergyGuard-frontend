import datetime
import json
import re
import subprocess
from collections import Counter
from unittest.mock import MagicMock, patch

from django.contrib.messages import get_messages
from django.contrib.sessions.models import Session
from django.contrib.staticfiles import finders
from django.core import mail
from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django_q.models import Task
import requests

from accounts.models import User
from core.tasks import (
    TASK_HISTORY_DAYS,
    BackupError,
    backup_database,
    clear_expired_sessions,
    purge_old_task_results,
)
from core.services.object_storage import MinioUploadError
from core.views.ai_models import AI_MODELS, CATEGORY_LABELS
from core.views.journeys import (
    INLINE_LINK, JOURNEYS, JOURNEYS_BY_SLUG, QUICK_START_SLUG, GROUPS, GUIDES, _paragraphs, _validate_journeys, journey_url,
)


class AIModelsViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="user@example.com", password="testpass123", is_active=True
        )

    def test_requires_login(self):
        response = self.client.get(reverse("ai_models"))
        self.assertEqual(response.status_code, 302)

    def test_renders_for_logged_in_user(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("ai_models"))
        self.assertEqual(response.status_code, 200)
        for model in AI_MODELS:
            self.assertContains(response, model["name"])

    def test_broken_cta_url_name_does_not_crash_page(self):
        """A single AI model referencing a renamed/removed URL name must not 500 the whole page."""
        self.client.force_login(self.user)
        broken_models = [dict(m) for m in AI_MODELS]
        broken_models[0]["cta_url_name"] = "this-url-name-does-not-exist"
        with patch("core.views.ai_models.AI_MODELS", broken_models):
            response = self.client.get(reverse("ai_models"))
        self.assertEqual(response.status_code, 200)

    def test_load_button_needs_a_main_action(self):
        """Without a cta the modal footer would show "Coming soon" next to the load button."""
        from core.views.ai_models import _validate_ai_models

        # An "available" card without a cta already fails as unreachable; a coming-soon one
        # with a load button is what this check is for.
        model = {
            "slug": "loader", "name": "Loader", "category": "forecasting", "color": "info",
            "badge": "coming_soon", "modal": True, "load_url_name": "ai_models",
        }
        with self.assertRaisesMessage(ImproperlyConfigured, "load_url_name"):
            _validate_ai_models([model])

    def _deeptsf_badge(self, has_role):
        self.client.force_login(self.user)
        with patch("core.views.ai_models.user_has_realm_role", return_value=has_role):
            response = self.client.get(reverse("ai_models"))
        return next(m for m in response.context["ai_models"] if m["slug"] == "deeptsf")["badge"]

    def test_deeptsf_badge_is_available_for_users_with_the_role(self):
        self.assertEqual(self._deeptsf_badge(has_role=True), "available")

    def test_deeptsf_badge_asks_for_access_without_the_role(self):
        self.assertEqual(self._deeptsf_badge(has_role=False), "request_access")


class StarterNotebookDownloadTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="user@example.com", password="testpass123", is_active=True
        )
        self.url = reverse("ai_model_notebook_download", args=["smart-building-forecasting"])

    def test_requires_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)

    def test_serves_the_notebook_under_its_own_name(self):
        """Section 8 of the notebook looks for itself as smart_building_forecasting.ipynb."""
        self.client.force_login(self.user)
        body = MagicMock()
        body.iter_chunks.return_value = iter([b'{"cells": []}'])
        with patch("core.views.ai_models.open_object_stream", return_value=(body, 13)) as mock_open:
            response = self.client.get(self.url)
            content = b"".join(response.streaming_content)
        mock_open.assert_called_once_with(
            bucket_name="notebooks", object_key="smart_building_forecasting.ipynb",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Content-Disposition"], 'attachment; filename="smart_building_forecasting.ipynb"'
        )
        self.assertEqual(content, b'{"cells": []}')
        body.close.assert_called_once()

    def test_storage_error_goes_back_to_ai_models_with_a_message(self):
        self.client.force_login(self.user)
        with patch(
            "core.views.ai_models.open_object_stream", side_effect=MinioUploadError("down"),
        ), self.assertLogs("core.views.ai_models", level="ERROR"):
            response = self.client.get(self.url, follow=True)
        self.assertRedirects(response, reverse("ai_models"))
        self.assertEqual(
            [str(m) for m in response.context["messages"]],
            ["The notebook could not be downloaded. Please try again later."],
        )

    def test_card_names_the_tutorial_dataset_and_links_the_download(self):
        """No download attribute: the browser would save a login page or an error page as the
        notebook. Content-Disposition alone makes the notebook a download."""
        self.client.force_login(self.user)
        response = self.client.get(reverse("ai_models"))
        self.assertContains(response, "SMART Building Energy Demand (Tutorial)")
        self.assertContains(response, f'href="{self.url}"')
        self.assertNotContains(response, f'href="{self.url}" download')


@override_settings(JUPYTERHUB_URL="https://hub.example.com/")
class StarterNotebookLoadTests(TestCase):
    ERROR = "The notebook could not be loaded into JupyterHub. Please try again later."

    def setUp(self):
        self.user = User.objects.create_user(
            email="user@example.com", password="testpass123", is_active=True
        )
        self.url = reverse("ai_model_notebook_load", args=["smart-building-forecasting"])

    def _post(self, **provision):
        self.client.force_login(self.user)
        with patch("core.views.ai_models.provision_user_datasets", **provision) as mock_provision:
            response = self.client.post(self.url)
        return response, mock_provision

    def _assert_back_with_error(self, response):
        self.assertRedirects(response, reverse("ai_models"), fetch_redirect_response=False)
        self.assertEqual([str(m) for m in get_messages(response.wsgi_request)], [self.ERROR])

    def test_requires_login(self):
        self.assertEqual(self.client.post(self.url).status_code, 302)
        self.assertFalse(self.client.post(self.url)["Location"].startswith("https://hub.example.com"))

    def test_get_goes_back_to_ai_models_without_loading(self):
        """A GET is the return from the login page after the session expired: no 405 page."""
        self.client.force_login(self.user)
        with patch("core.views.ai_models.provision_user_datasets") as mock_provision:
            response = self.client.get(self.url)
        self.assertRedirects(response, reverse("ai_models"), fetch_redirect_response=False)
        mock_provision.assert_not_called()

    def test_loads_the_notebook_and_opens_it_in_jupyterhub(self):
        response, mock_provision = self._post(return_value={
            "notebooks_provisioned": ["smart_building_forecasting.ipynb"], "errors": [],
        })
        mock_provision.assert_called_once_with(
            "user@example.com", {}, notebooks=["smart_building_forecasting.ipynb"],
        )
        self.assertRedirects(
            response,
            "https://hub.example.com/user/user@example.com/lab/tree/notebooks/smart_building_forecasting.ipynb",
            fetch_redirect_response=False,
        )

    def test_a_notebook_the_user_already_has_still_opens(self):
        """The server keeps the user's copy and lists nothing as provisioned: not an error."""
        response, _ = self._post(return_value={"notebooks_provisioned": [], "errors": []})
        self.assertTrue(response["Location"].startswith("https://hub.example.com/user/"))

    def test_errors_reported_by_the_server_go_back_with_a_message(self):
        with self.assertLogs("core.views.ai_models", level="ERROR"):
            response, _ = self._post(return_value={"notebooks_provisioned": [], "errors": ["not found"]})
        self._assert_back_with_error(response)

    def test_a_response_without_the_notebooks_list_is_not_a_success(self):
        """provision_user_datasets returns {} for a non-JSON answer: the outcome is unknown."""
        with self.assertLogs("core.views.ai_models", level="ERROR"):
            response, _ = self._post(return_value={})
        self._assert_back_with_error(response)

    def test_server_unreachable_goes_back_with_a_message(self):
        response, _ = self._post(side_effect=requests.RequestException("down"))
        self._assert_back_with_error(response)

    def test_card_shows_load_and_download(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("ai_models"))
        self.assertContains(response, f'<form method="post" action="{self.url}">')
        self.assertContains(response, "Load notebook")
        self.assertContains(response, "Download notebook")


@override_settings(JUPYTERHUB_URL="https://hub.example.com/")
class BerStartupNotebookTests(TestCase):
    """The BER Start-up card serves its own notebook through the same views as the quick start."""

    def setUp(self):
        self.user = User.objects.create_user(
            email="user@example.com", password="testpass123", is_active=True
        )
        self.client.force_login(self.user)

    def test_downloads_its_own_notebook_under_its_name(self):
        body = MagicMock()
        body.iter_chunks.return_value = iter([b"{}"])
        with patch("core.views.ai_models.open_object_stream", return_value=(body, 2)) as mock_open:
            response = self.client.get(reverse("ai_model_notebook_download", args=["ber-startup"]))
            b"".join(response.streaming_content)
        mock_open.assert_called_once_with(bucket_name="notebooks", object_key="ber_startup_J2.ipynb")
        self.assertEqual(response["Content-Disposition"], 'attachment; filename="ber_startup_J2.ipynb"')

    def test_loads_its_own_notebook_and_opens_it(self):
        with patch("core.views.ai_models.provision_user_datasets", return_value={
            "notebooks_provisioned": ["ber_startup_J2.ipynb"], "errors": [],
        }) as mock_provision:
            response = self.client.post(reverse("ai_model_notebook_load", args=["ber-startup"]))
        mock_provision.assert_called_once_with("user@example.com", {}, notebooks=["ber_startup_J2.ipynb"])
        self.assertRedirects(
            response,
            "https://hub.example.com/user/user@example.com/lab/tree/notebooks/ber_startup_J2.ipynb",
            fetch_redirect_response=False,
        )

    def test_card_shows_load_and_download_for_its_notebook(self):
        response = self.client.get(reverse("ai_models"))
        self.assertContains(response, "BER Start-up")
        self.assertContains(
            response, f'<form method="post" action="{reverse("ai_model_notebook_load", args=["ber-startup"])}">'
        )
        self.assertContains(response, f'href="{reverse("ai_model_notebook_download", args=["ber-startup"])}"')

    def test_a_card_without_a_notebook_has_no_notebook_views(self):
        """Only cards that name a notebook can be loaded or downloaded: no other file of the bucket."""
        with patch("core.views.ai_models.open_object_stream") as mock_open, \
                patch("core.views.ai_models.provision_user_datasets") as mock_provision:
            for slug in ("deeptsf", "no-such-card"):
                self.assertEqual(
                    self.client.get(reverse("ai_model_notebook_download", args=[slug])).status_code, 404
                )
                self.assertEqual(
                    self.client.post(reverse("ai_model_notebook_load", args=[slug])).status_code, 404
                )
        mock_open.assert_not_called()
        mock_provision.assert_not_called()

    def test_a_notebook_card_must_open_a_modal(self):
        from core.views.ai_models import _validate_ai_models
        card = dict(next(model for model in AI_MODELS if model["slug"] == "ber-startup"), modal=False)
        with self.assertRaises(ImproperlyConfigured):
            _validate_ai_models([card])


@override_settings(JUPYTERHUB_URL="https://hub.example.com/")
class RdnFrequencyNotebookTests(TestCase):
    """The RDN Grid Frequency card serves rdn_frequency_J2.ipynb, under the name that section 9
    of the notebook looks for when it packs the code analysis ZIP (NOTEBOOK_FILE)."""

    def setUp(self):
        self.user = User.objects.create_user(
            email="user@example.com", password="testpass123", is_active=True
        )
        self.client.force_login(self.user)

    def test_downloads_its_own_notebook_under_its_name(self):
        body = MagicMock()
        body.iter_chunks.return_value = iter([b"{}"])
        with patch("core.views.ai_models.open_object_stream", return_value=(body, 2)) as mock_open:
            response = self.client.get(reverse("ai_model_notebook_download", args=["rdn-grid-frequency"]))
            b"".join(response.streaming_content)
        mock_open.assert_called_once_with(bucket_name="notebooks", object_key="rdn_frequency_J2.ipynb")
        self.assertEqual(response["Content-Disposition"], 'attachment; filename="rdn_frequency_J2.ipynb"')

    def test_loads_its_own_notebook_and_opens_it(self):
        with patch("core.views.ai_models.provision_user_datasets", return_value={
            "notebooks_provisioned": ["rdn_frequency_J2.ipynb"], "errors": [],
        }) as mock_provision:
            response = self.client.post(reverse("ai_model_notebook_load", args=["rdn-grid-frequency"]))
        mock_provision.assert_called_once_with("user@example.com", {}, notebooks=["rdn_frequency_J2.ipynb"])
        self.assertRedirects(
            response,
            "https://hub.example.com/user/user@example.com/lab/tree/notebooks/rdn_frequency_J2.ipynb",
            fetch_redirect_response=False,
        )

    def test_card_shows_load_and_download_for_its_notebook(self):
        response = self.client.get(reverse("ai_models"))
        self.assertContains(response, "RDN Grid Frequency")
        self.assertContains(
            response,
            f'<form method="post" action="{reverse("ai_model_notebook_load", args=["rdn-grid-frequency"])}">',
        )


class DashboardAIModelsChartTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="user@example.com", password="testpass123", is_active=True
        )
        self.client.force_login(self.user)

    def test_donut_data_counts_only_available_ai_models(self):
        """Since ef3fc44 the dashboard counts what users can actually use: models
        that are "request access" or "coming soon" are left out of the donut."""
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 200)

        content = response.content.decode()
        marker = 'id="ai-models-donut-data"'
        start = content.index(marker)
        script_start = content.index(">", start) + 1
        script_end = content.index("</script>", script_start)
        chart_data = json.loads(content[script_start:script_end])

        available = [model for model in AI_MODELS if model["badge"] == "available"]
        expected_counts = {
            CATEGORY_LABELS[category_key]: count
            for category_key, count in Counter(model["category"] for model in available).items()
        }
        actual_counts = {row["category"]: row["value"] for row in chart_data}

        self.assertEqual(actual_counts, expected_counts)
        self.assertEqual(sum(actual_counts.values()), len(available))


@override_settings(ADMINS=[("Admin", "admin@example.com")])
class RequestAIModelAccessTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="user@example.com", password="testpass123", is_active=True
        )
        self.client.force_login(self.user)

    def test_requires_login(self):
        self.client.logout()
        response = self.client.post(
            reverse("ai_model_request_access"), {"model_slug": "deeptsf"}
        )
        self.assertEqual(response.status_code, 302)

    def test_get_not_allowed(self):
        response = self.client.get(reverse("ai_model_request_access"))
        self.assertEqual(response.status_code, 405)

    def test_unknown_slug_shows_error_and_sends_no_mail(self):
        response = self.client.post(
            reverse("ai_model_request_access"), {"model_slug": "does-not-exist"}
        )
        self.assertRedirects(response, reverse("ai_models"))
        self.assertEqual(len(mail.outbox), 0)

    def test_existing_slug_without_request_access_shows_error_and_sends_no_mail(self):
        response = self.client.post(
            reverse("ai_model_request_access"), {"model_slug": "smart-energy-optimiser"}
        )
        self.assertRedirects(response, reverse("ai_models"))
        self.assertEqual(len(mail.outbox), 0)

    def test_ajax_existing_slug_without_request_access_returns_json_error(self):
        response = self.client.post(
            reverse("ai_model_request_access"),
            {"model_slug": "smart-energy-optimiser"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(response.status_code, 400)
        data = json.loads(response.content)
        self.assertFalse(data["success"])
        self.assertEqual(len(mail.outbox), 0)

    def test_valid_slug_emails_admins(self):
        response = self.client.post(
            reverse("ai_model_request_access"), {"model_slug": "deeptsf"}
        )
        self.assertRedirects(response, reverse("ai_models"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("DeepTSF", mail.outbox[0].subject)
        self.assertIn(self.user.email, mail.outbox[0].body)

    def test_ajax_valid_slug_returns_json_success_and_emails_admins(self):
        response = self.client.post(
            reverse("ai_model_request_access"),
            {"model_slug": "deeptsf"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.content)
        self.assertTrue(data["success"])
        self.assertIn("DeepTSF", data["message"])
        self.assertEqual(len(mail.outbox), 1)

    def test_ajax_unknown_slug_returns_json_error_and_sends_no_mail(self):
        response = self.client.post(
            reverse("ai_model_request_access"),
            {"model_slug": "does-not-exist"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(response.status_code, 400)
        data = json.loads(response.content)
        self.assertFalse(data["success"])
        self.assertEqual(len(mail.outbox), 0)

    def test_ajax_mail_failure_returns_json_error(self):
        with patch("core.views.ai_models.mail_admins", side_effect=Exception("smtp down")):
            response = self.client.post(
                reverse("ai_model_request_access"),
                {"model_slug": "deeptsf"},
                HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            )
        self.assertEqual(response.status_code, 502)
        data = json.loads(response.content)
        self.assertFalse(data["success"])


class LegalDocRedirectTests(TestCase):
    def test_extensionless_links_inside_the_pdfs_redirect_to_the_published_files(self):
        from main.urls import LEGAL_DOC_ALIASES
        for alias, filename in LEGAL_DOC_ALIASES.items():
            response = self.client.get(f'/static/assets/docs/{alias}')
            self.assertRedirects(response, f'/static/assets/docs/{filename}', fetch_redirect_response=False)


class JourneysViewTests(TestCase):
    def setUp(self):
        # Creating a user registers it in MLflow (accounts.models signal); keep the test offline.
        with patch("projects.services.mlflow_client.create_mlflow_user"):
            self.user = User.objects.create_user(
                email="journeys@example.com", password="testpass123", is_active=True
            )

    def test_requires_login(self):
        self.assertEqual(self.client.get(reverse("guides")).status_code, 302)
        self.assertEqual(self.client.get(reverse("guide_detail", args=["first-experiment"])).status_code, 302)
        self.assertEqual(self.client.get(reverse("documentation")).status_code, 302)

    def test_guides_page_lists_every_journey_under_its_group(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("guides"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'{GUIDES["title"]}</h2>')
        html = response.content.decode()
        # The groups, in the order of GROUPS, each with a pill that jumps to it
        starts = [html.index(f'id="{key}"') for key in GROUPS]
        self.assertEqual(starts, sorted(starts))
        for key, group in GROUPS.items():
            self.assertIn(f'href="#{key}"', html)
            self.assertIn(group["title"], html)
            self.assertIn(group["description"], html)
        bounds = starts + [html.index("<footer")]
        for (key, _group), start, end in zip(GROUPS.items(), bounds, bounds[1:]):
            with self.subTest(group=key):
                for journey in JOURNEYS:
                    self.assertEqual(journey_url(journey) in html[start:end], journey["group"] == key, journey["slug"])

    def test_detail_shows_every_step_and_its_link(self):
        self.client.force_login(self.user)
        for journey in JOURNEYS:
            response = self.client.get(journey_url(journey))
            self.assertEqual(response.status_code, 200)
            for step in journey.get("steps", []):
                self.assertContains(response, step["title"])
                if step.get("link"):
                    self.assertContains(response, reverse(step["link"]["url_name"], kwargs=step["link"].get("kwargs")))

    def test_reference_material_is_shown_outside_the_steps(self):
        self.client.force_login(self.user)
        guide = JOURNEYS_BY_SLUG["custom-kernels"]
        html = self.client.get(journey_url(guide)).content.decode()
        intro = html.index("data-journey-intro")
        reference = html.index("data-journey-reference")
        steps = html.index(">Steps</h6>")
        extras = html.index("data-journey-extras")
        notes = html.index("data-journey-notes")
        self.assertLess(intro, reference)
        self.assertLess(reference, steps)
        self.assertLess(steps, extras)
        self.assertLess(extras, notes)
        # The extras are not numbered steps
        self.assertEqual(html[steps:extras].count("data-journey-step"), len(guide["steps"]))
        self.assertNotIn("data-journey-step", html[extras:])
        for extra in guide["extras"]:
            self.assertIn(extra["title"], html[extras:notes])
        self.assertIn("eg-new-kernel --list", html[reference:steps])

    def test_quick_start_lists_its_limitations_before_the_steps(self):
        self.client.force_login(self.user)
        guide = JOURNEYS_BY_SLUG[QUICK_START_SLUG]
        html = self.client.get(journey_url(guide)).content.decode()
        limitations = html.index("data-journey-limitations")
        steps = html.index(">Steps</h6>")
        self.assertLess(limitations, steps)
        self.assertEqual(html[limitations:steps].count("<li"), len(guide["limitations"]))

    def test_each_optional_block_is_shown_only_when_the_journey_has_its_field(self):
        self.client.force_login(self.user)
        for journey in JOURNEYS:
            html = self.client.get(journey_url(journey)).content.decode()
            for field in ("intro", "limitations", "reference", "extras", "notes"):
                with self.subTest(journey=journey["slug"], field=field):
                    self.assertEqual(f"data-journey-{field}" in html, bool(journey.get(field)))

    def test_every_inline_link_to_a_page_resolves(self):
        # Links to other journeys are checked at import (_validate_journeys); links to
        # pages cannot be, as the URLconf is not loaded then.
        for journey in JOURNEYS:
            for paragraph in _paragraphs(journey):
                for _label, target in INLINE_LINK.findall(paragraph):
                    if not target.startswith("journey:"):
                        with self.subTest(journey=journey["slug"], target=target):
                            reverse(target)

    def test_validation_rejects_malformed_journeys(self):
        guide = JOURNEYS_BY_SLUG["first-experiment"]
        cases = {
            "unknown field": dict(guide, limitation=["typo"]),
            "unknown group": dict(guide, group="tutorials"),
            "paragraphs as a string": dict(guide, notes="one note"),
            "unknown step field": dict(guide, steps=[dict(guide["steps"][0], reslut="typo")]),
            "extra without a title": dict(guide, extras=[{"body": ["text"]}]),
            "link to an unknown journey": dict(guide, notes=["See [this](journey:no-such-journey)."]),
            "template and steps": dict(guide, template="core/guides/robustness.html"),
            "unknown template": dict(
                {k: v for k, v in guide.items() if k != "steps"}, template="core/guides/no-such-guide.html"
            ),
            "notebook not a string": dict(guide, steps=[dict(guide["steps"][0], notebook=["section 1"])]),
            "part not a dict": dict(guide, steps=[dict(guide["steps"][0], part="Part A")]),
            "part without a title": dict(guide, steps=[dict(guide["steps"][0], part={"label": "Part A"})]),
            "unknown part field": dict(
                guide, steps=[dict(guide["steps"][0], part={"label": "Part A", "title": "x", "time": "1 h"})]
            ),
            "two parts with one label": dict(guide, steps=[
                dict(guide["steps"][0], part={"label": "Part A", "title": "x"}),
                dict(guide["steps"][1], part={"label": "Part A", "title": "y"}),
            ]),
            "first step outside the parts": dict(guide, steps=[
                guide["steps"][0], dict(guide["steps"][1], part={"label": "Part A", "title": "x"}),
            ]),
        }
        quick_start = JOURNEYS_BY_SLUG[QUICK_START_SLUG]
        for name, broken in cases.items():
            with self.subTest(name):
                with self.assertRaises(ImproperlyConfigured):
                    _validate_journeys([quick_start, broken])
        _validate_journeys(JOURNEYS)  # the real list passes

    def test_journey_in_parts_shows_each_part_above_its_first_step(self):
        self.client.force_login(self.user)
        journey = JOURNEYS_BY_SLUG["ber-startup"]
        html = self.client.get(journey_url(journey)).content.decode()
        starts = [number for number, step in enumerate(journey["steps"], start=1) if step.get("part")]
        self.assertEqual(html.count("data-journey-part"), len(starts))
        for number in starts:
            part = journey["steps"][number - 1]["part"]
            with self.subTest(part=part["label"]):
                heading = html.index(f'id="part-{slugify(part["label"])}"')
                step = html.index(f'id="step-{number}"')
                self.assertLess(heading, step)
                self.assertIn(f'{part["title"]}</h3>', html[heading:step])
                self.assertIn(part["duration"], html[heading:step])
                if number > 1:
                    # The step before a part has no border of its own above the part's heading
                    step_item = html.rindex("<li", 0, step)
                    heading_item = html.rindex("<li", 0, step_item)
                    previous = html.rindex("<li", 0, heading_item)
                    self.assertIn("data-journey-step", html[previous:html.index(">", previous)])
                    self.assertNotIn("border-bottom", html[previous:html.index(">", previous)])
        # The steps keep one numbering across the parts
        self.assertEqual(html.count("data-journey-step"), len(journey["steps"]))

    def test_steps_name_their_notebook_section_only_when_they_have_one(self):
        self.client.force_login(self.user)
        for journey in JOURNEYS:
            with self.subTest(journey=journey["slug"]):
                html = self.client.get(journey_url(journey)).content.decode()
                with_notebook = [step for step in journey.get("steps", []) if step.get("notebook")]
                self.assertEqual(html.count("data-journey-notebook"), len(with_notebook))
                for step in with_notebook:
                    self.assertIn(step["notebook"], html)
        self.assertTrue(any(step.get("notebook") for step in JOURNEYS_BY_SLUG["ber-startup"]["steps"]))

    def test_journey_with_its_own_template_keeps_the_journey_page_around_it(self):
        self.client.force_login(self.user)
        guide = JOURNEYS_BY_SLUG["robustness-guide"]
        response = self.client.get(journey_url(guide))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/guides/robustness.html")
        html = response.content.decode()
        self.assertIn(f"{guide['title']}</h2>", html)
        self.assertIn(guide["duration"], html)
        self.assertIn("data-robustness-guide", html)
        self.assertIn("<table", html)
        # Its own content replaces the numbered steps
        self.assertNotIn(">Steps</h6>", html)

    def test_every_journey_page_has_the_on_this_page_pane_and_its_entries(self):
        self.client.force_login(self.user)
        for journey in JOURNEYS:
            with self.subTest(journey=journey["slug"]):
                html = self.client.get(journey_url(journey)).content.decode()
                self.assertEqual(html.count("data-doc-toc-column"), 1)
                self.assertIn("assets/js/doc-toc.js", html)
                ids = re.findall(r'id="([^"]+)"[^>]*data-toc-label="[^"]+"', html)
                self.assertEqual(len(ids), len(set(ids)), "pane entries need unique ids")
                if journey.get("steps"):
                    # The steps in order, each part's heading just before its first step
                    expected = []
                    for number, step in enumerate(journey["steps"], start=1):
                        if step.get("part"):
                            expected.append(f"part-{slugify(step['part']['label'])}")
                        expected.append(f"step-{number}")
                    self.assertEqual(ids[: len(expected)], expected)
        robustness = self.client.get(journey_url(JOURNEYS_BY_SLUG["robustness-guide"])).content.decode()
        self.assertEqual(
            re.findall(r'id="([^"]+)" data-toc-number', robustness),
            ["idea", "terms", "data-range", "step-by-step", "results", "supported", "problems"],
        )

    def test_card_of_a_journey_without_steps_shows_no_step_count(self):
        self.client.force_login(self.user)
        html = self.client.get(reverse("guides")).content.decode()
        # A whole number, so that a journey of 10 steps does not count
        self.assertIsNone(re.search(r"(?<!\d)0 steps", html))
        guide = JOURNEYS_BY_SLUG["robustness-guide"]
        self.assertIn(f"{guide['duration']} · {guide['tools']}", html)

    def test_platform_at_a_glance_shows_its_two_tables(self):
        self.client.force_login(self.user)
        guide = JOURNEYS_BY_SLUG["platform-at-a-glance"]
        self.assertEqual(guide["group"], "reference")
        response = self.client.get(journey_url(guide))
        self.assertTemplateUsed(response, "core/guides/platform-at-a-glance.html")
        html = response.content.decode()
        self.assertEqual(html.count("<table"), 2)
        self.assertEqual(re.findall(r'id="([^"]+)" data-toc-number', html), ["main-platform", "project-tools"])
        # The words of the project, not of the platform, stay out of it
        self.assertNotRegex(html, r"\bJ[12]s?\b")

    def test_quick_start_links_to_platform_at_a_glance(self):
        self.client.force_login(self.user)
        html = self.client.get(journey_url(JOURNEYS_BY_SLUG[QUICK_START_SLUG])).content.decode()
        intro = html[html.index("data-journey-intro"):html.index("data-journey-limitations")]
        self.assertIn(f'href="{journey_url(JOURNEYS_BY_SLUG["platform-at-a-glance"])}"', intro)

    def test_assessment_guide_links_to_the_robustness_guide(self):
        self.client.force_login(self.user)
        html = self.client.get(journey_url(JOURNEYS_BY_SLUG["assess-project"])).content.decode()
        self.assertIn(f'href="{journey_url(JOURNEYS_BY_SLUG["robustness-guide"])}"', html)

    def test_every_step_image_exists_and_has_alt_text(self):
        for journey in JOURNEYS:
            for step in journey.get("steps", []):
                for image in step.get("images", []):
                    self.assertIsNotNone(finders.find(image["src"]), image["src"])
                    self.assertTrue(image.get("alt"), image["src"])

    def test_unknown_journey_is_not_found(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("guide_detail", args=["no-such-journey"])).status_code, 404)

    def test_broken_step_link_does_not_crash_the_page(self):
        self.client.force_login(self.user)
        guide = JOURNEYS_BY_SLUG["first-experiment"]
        broken = dict(guide, steps=[dict(guide["steps"][0], link={"label": "x", "url_name": "no-such-url"})])
        with patch("core.views.journeys.JOURNEYS_BY_SLUG", {broken["slug"]: broken}):
            response = self.client.get(reverse("guide_detail", args=[broken["slug"]]))
        self.assertEqual(response.status_code, 200)

    def test_old_links_redirect_to_the_guides(self):
        # 302, not 301: browsers would cache a permanent redirect for good.
        for old in ("tutorials", "how-to-guides", "getting-started"):
            with self.subTest(old):
                self.assertRedirects(self.client.get(f"/documentation/{old}/"), reverse("guides"),
                                     status_code=302, fetch_redirect_response=False)
                self.assertRedirects(self.client.get(f"/documentation/{old}/quick-start/"),
                                     reverse("guide_detail", args=["quick-start"]),
                                     status_code=302, fetch_redirect_response=False)

    def test_sidebar_links_to_documentation_not_to_journeys(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard"))
        html = response.content.decode()
        sidebar = html[html.index('id="navbarVerticalNav"'):html.index('navbar-vertical-footer')]
        self.assertIn(f'href="{reverse("documentation")}"', sidebar)
        self.assertNotIn(f'href="{reverse("guides")}"', sidebar)

    def test_team_banner_suggests_the_quick_start(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard"))
        self.assertContains(response, 'id="dashboard-team-banner"')
        self.assertContains(response, 'data-dismiss-storage="session"')
        self.assertContains(response, f'href="{reverse("guide_detail", args=[QUICK_START_SLUG])}"')
        self.assertContains(response, f'href="{reverse("team_management")}?create=1"')

    def test_quick_start_is_an_end_to_end_journey(self):
        # The dashboard links to it; a renamed or moved slug must fail here, not 404 there.
        self.assertEqual(JOURNEYS_BY_SLUG[QUICK_START_SLUG]["group"], "journeys")
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("guide_detail", args=[QUICK_START_SLUG])).status_code, 200)

    def test_team_members_get_the_documentation_banner_instead(self):
        from accounts.models import Profile, Team
        self.user.profile.team = Team.objects.create(name="Grid team")
        self.user.profile.team_role = Profile.Team_Role.ADMIN
        self.user.profile.save()
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard"))
        self.assertNotContains(response, 'id="dashboard-team-banner"')
        html = response.content.decode()
        start = html.index('id="dashboard-journeys-banner"')
        banner = html[start:html.index("data-banner-close", start)]  # up to the banner's close button
        self.assertIn(f'href="{reverse("documentation")}"', banner)

    def test_documentation_leads_to_the_guides(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("documentation"))
        self.assertNotContains(response, "Best practices")
        html = response.content.decode()
        self.assertEqual(html.count(f'href="{reverse("guides")}"'), 1)
        self.assertContains(response, GUIDES["title"])
        self.assertContains(response, GUIDES["description"])
        content = html[html.index("Documentation</h2>"):html.index("<footer")]
        self.assertNotIn('href="#"', content)  # no dead cards left

    def test_journeys_live_under_documentation(self):
        self.assertEqual(reverse("guides"), "/documentation/guides/")
        self.client.force_login(self.user)
        for journey in JOURNEYS:
            self.assertEqual(journey_url(journey), f"/documentation/guides/{journey['slug']}/")
            response = self.client.get(journey_url(journey))
            self.assertContains(response, f'<a href="{reverse("documentation")}">Documentation</a>')
            self.assertContains(response, f'<a href="{reverse("guides")}">{GUIDES["title"]}</a>')


class JourneyInlineLinkTests(TestCase):
    def test_links_to_another_journey_and_escapes_the_rest(self):
        from core.views.journeys import _render_paragraph

        html = _render_paragraph('Use <b>this</b> or [contribute your own](journey:contribute-dataset).')
        self.assertIn(f'<a href="{reverse("guide_detail", args=["contribute-dataset"])}">contribute your own</a>', html)
        self.assertIn('&lt;b&gt;this&lt;/b&gt;', html)

    def test_bold_text(self):
        from core.views.journeys import _render_paragraph

        html = _render_paragraph('Only **from the <dashboard>**, see [this](journey:contribute-dataset).')
        self.assertIn('<strong>from the &lt;dashboard&gt;</strong>', html)

    def test_links_to_a_platform_page(self):
        from core.views.journeys import _render_paragraph

        self.assertIn(f'<a href="{reverse("datasets_list")}">datasets</a>', _render_paragraph('See [datasets](datasets_list).'))

    def test_unknown_target_is_shown_as_plain_text(self):
        from core.views.journeys import _render_paragraph

        self.assertEqual(_render_paragraph('A [missing](journey:no-such-journey) link.'), 'A missing link.')


class NextJourneyTests(TestCase):
    def setUp(self):
        with patch("projects.services.mlflow_client.create_mlflow_user"):
            self.user = User.objects.create_user(email="next@example.com", password="testpass123", is_active=True)

    @staticmethod
    def _group(key):
        return [journey for journey in JOURNEYS if journey["group"] == key]

    def _ordered(self):
        """Every journey in the order of the Guides page: group by group."""
        return [journey for key in GROUPS for journey in self._group(key)]

    def test_each_journey_suggests_the_one_after_it_in_its_group(self):
        self.client.force_login(self.user)
        for key in GROUPS:
            journeys = self._group(key)
            for journey, following in zip(journeys, journeys[1:]):
                with self.subTest(journey["slug"]):
                    response = self.client.get(journey_url(journey))
                    self.assertEqual(response.context["next_journey"]["slug"], following["slug"])
                    self.assertContains(response, "Up next")
                    self.assertContains(response, journey_url(following))
                    self.assertContains(response, following["title"])

    def test_last_journey_of_a_group_leads_to_the_next_group(self):
        # The quick start ends with "Continue with the how-to guides", not with a single guide
        self.client.force_login(self.user)
        keys = list(GROUPS)
        for key, following in zip(keys, keys[1:]):
            with self.subTest(key):
                response = self.client.get(journey_url(self._group(key)[-1]))
                self.assertIsNone(response.context["next_journey"])
                self.assertContains(response, "Up next")
                self.assertContains(response, f'href="{reverse("guides")}#{following}"')
                self.assertContains(response, f'Continue with the {GROUPS[following]["title"].lower()}')

    def test_last_journey_of_the_last_group_has_nothing_next(self):
        self.client.force_login(self.user)
        response = self.client.get(journey_url(self._ordered()[-1]))
        self.assertNotContains(response, "Up next")

    def test_every_group_has_a_journey(self):
        for key in GROUPS:
            self.assertTrue(self._group(key), key)

    def test_cards_follow_the_order_of_journeys(self):
        self.client.force_login(self.user)
        html = self.client.get(reverse("guides")).content.decode()
        positions = [html.index(journey_url(j)) for j in self._ordered()]
        self.assertEqual(positions, sorted(positions))


class HousekeepingTaskTests(TestCase):
    def make_task(self, task_id, days_ago, success):
        stopped = timezone.now() - datetime.timedelta(days=days_ago)
        Task.objects.create(id=task_id, name=task_id, func="x", started=stopped, stopped=stopped, success=success)

    def test_purges_task_results_older_than_the_limit(self):
        self.make_task("old-ok", TASK_HISTORY_DAYS + 1, success=True)
        self.make_task("old-failed", TASK_HISTORY_DAYS + 1, success=False)
        self.make_task("recent-failed", TASK_HISTORY_DAYS - 1, success=False)
        self.assertEqual(purge_old_task_results(), 2)
        self.assertEqual(list(Task.objects.values_list("id", flat=True)), ["recent-failed"])

    def test_clears_only_expired_sessions(self):
        now = timezone.now()
        Session.objects.create(session_key="expired", session_data="", expire_date=now - datetime.timedelta(minutes=1))
        Session.objects.create(session_key="active", session_data="", expire_date=now + datetime.timedelta(minutes=30))
        self.assertEqual(clear_expired_sessions(), 1)
        self.assertEqual(list(Session.objects.values_list("session_key", flat=True)), ["active"])


@patch("core.tasks.boto3.client")
@patch("core.tasks.subprocess.run")
class DatabaseBackupTaskTests(TestCase):
    @override_settings(BACKUP_S3_BUCKET="")
    def test_skipped_without_a_bucket(self, run, client):
        self.assertTrue(backup_database().startswith("skipped"))
        run.assert_not_called()

    @override_settings(BACKUP_S3_BUCKET="db-backups")
    def test_uploads_the_dump(self, run, client):
        run.return_value = subprocess.CompletedProcess([], 0, stderr=b"")
        key = backup_database()
        self.assertRegex(key, r"^energyguard-\d{4}-\d\d-\d\dT\d{6}Z\.dump$")
        client.return_value.upload_fileobj.assert_called_once()
        self.assertEqual(client.return_value.upload_fileobj.call_args.args[1:], ("db-backups", key))

    @override_settings(BACKUP_S3_BUCKET="db-backups", ADMINS=[("Admin", "admin@example.com")])
    def test_failed_dump_emails_the_admins_and_fails_the_task(self, run, client):
        run.return_value = subprocess.CompletedProcess([], 1, stderr=b"connection refused")
        with self.assertLogs("core.tasks", "ERROR"), self.assertRaises(BackupError):
            backup_database()
        client.return_value.upload_fileobj.assert_not_called()
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("connection refused", mail.outbox[0].body)
