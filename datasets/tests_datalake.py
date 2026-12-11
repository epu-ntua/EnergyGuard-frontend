import gzip
import io
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory, SimpleTestCase

from datasets.models import Dataset


def _anonymous_request(path="/"):
    """A GET request carrying a user, as the real middleware stack would.

    The dataset views scope their lookup with `Dataset.objects.visible_to(request.user)`,
    so a request without `.user` no longer resembles anything the view can receive.
    """
    request = RequestFactory().get(path)
    request.user = AnonymousUser()
    return request
from datasets.services.datalake import PARTNER_DATABASES, UnknownPartnerError, resolve_partner
from datasets.services.pilot import PILOT_PARTNERS, pilot_object_key


class PilotPartnerResolutionTests(SimpleTestCase):
    def _dataset(self, *, data_file="", metadata=None):
        return Dataset(name="d", data_file=data_file, metadata=metadata, size_gb=1)

    def test_metadata_declares_partner(self):
        dataset = self._dataset(metadata={"pilot_partner": "rdn"})
        self.assertEqual(dataset.pilot_partner, "RDN")
        self.assertTrue(dataset.is_pilot)

    def test_pilot_key_prefix_declares_partner(self):
        dataset = self._dataset(data_file="pilot_datasets/CEDER/CEDER.csv.gz")
        self.assertEqual(dataset.pilot_partner, "CEDER")

    def test_metadata_wins_over_key_prefix(self):
        dataset = self._dataset(
            data_file="pilot_datasets/CEDER/x.csv.gz", metadata={"pilot_partner": "BER"}
        )
        self.assertEqual(dataset.pilot_partner, "BER")

    def test_pilot_object_key_layout(self):
        self.assertEqual(pilot_object_key("rea"), "pilot_datasets/REA/REA.csv.gz")

    def test_partner_registries_agree(self):
        self.assertEqual(set(PILOT_PARTNERS), set(PARTNER_DATABASES))

    def test_regular_minio_dataset_is_not_pilot(self):
        dataset = self._dataset(data_file="user_theo/my-data/my.csv")
        self.assertIsNone(dataset.pilot_partner)
        self.assertFalse(dataset.is_pilot)

    def test_unknown_partner_is_ignored(self):
        dataset = self._dataset(
            data_file="pilot_datasets/NOPE/x.csv.gz", metadata={"pilot_partner": "NOPE"}
        )
        self.assertIsNone(dataset.pilot_partner)

    def test_resolve_partner_maps_to_database(self):
        self.assertEqual(resolve_partner("rdn"), "TEF1_RDN")
        self.assertEqual(resolve_partner(" ENGREEN "), "TEF7_ENGREEN")
        with self.assertRaises(UnknownPartnerError):
            resolve_partner("BOGUS")


class GzipPreviewTests(SimpleTestCase):
    def _dataset(self, key):
        dataset = Dataset(name="d", size_gb=1, data_file=key, bucket_name="datasets")
        dataset.id = 7
        return dataset

    def _client_returning(self, payload):
        client = MagicMock()

        def get_object(**kwargs):
            rng = kwargs.get("Range", "")
            if rng == "bytes=0-3":
                return {"Body": io.BytesIO(payload[:4])}
            return {"Body": io.BytesIO(payload)}

        client.get_object.side_effect = get_object
        return client

    def test_gzipped_csv_is_inflated_for_preview(self):
        from datasets.views import preview as preview_view

        csv_bytes = b"ts_id,sensor_id\n" + b"".join(
            f"{i},sensor_{i}\n".encode() for i in range(500)
        )
        payload = gzip.compress(csv_bytes)

        dataset = self._dataset("pilot_datasets/REA/REA.csv.gz")
        with patch.object(preview_view, "get_object_or_404", return_value=dataset), \
             patch.object(
                 preview_view, "build_minio_client",
                 return_value=self._client_returning(payload),
             ):
            response = preview_view.dataset_preview.__wrapped__(
                _anonymous_request(), 7
            )

        body = json.loads(response.content)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body["headers"], ["ts_id", "sensor_id"])
        self.assertEqual(body["rows"][0], ["0", "sensor_0"])
        # Data rows only: the header row is not one of them
        self.assertEqual(len(body["rows"]), preview_view.PREVIEW_MAX_ROWS)
        self.assertTrue(body["truncated"])

    def test_preview_counts_data_rows_and_says_whether_there_are_more(self):
        from datasets.views.preview import _parse_csv

        def csv_with(n):
            return b"a,b\n" + b"".join(f"{i},{i}\n".encode() for i in range(n))

        for n, expected_rows, expected_truncated in ((3, 3, False), (50, 50, False), (51, 50, True)):
            with self.subTest(rows_in_file=n):
                headers, rows, truncated = _parse_csv(csv_with(n), 50)
                self.assertEqual(headers, ["a", "b"])
                self.assertEqual(len(rows), expected_rows)
                self.assertEqual(rows[0], ["0", "0"])
                self.assertEqual(truncated, expected_truncated)
        self.assertEqual(_parse_csv(b"", 50), ([], [], False))

    def test_full_chunk_means_more_rows_and_drops_the_cut_one(self):
        from datasets.views import preview as preview_view

        # Few, wide rows: under 50 of them fill the chunk, and the read stops mid-row
        wide = b"a,b\n" + b"".join(f"{i},{'x' * 20_000}\n".encode() for i in range(30))
        chunk = wide[:preview_view.PREVIEW_CHUNK_BYTES]
        body = json.loads(preview_view._preview_response(chunk, chunk).content)
        self.assertTrue(body["truncated"])
        self.assertTrue(all(len(row[1]) == 20_000 for row in body["rows"]))

        # The whole file fits: every row, and nothing more to show
        small = b"a,b\n1,2\n3,4\n"
        body = json.loads(preview_view._preview_response(small, small).content)
        self.assertEqual(body["rows"], [["1", "2"], ["3", "4"]])
        self.assertFalse(body["truncated"])

    def test_truncated_gzip_stream_still_previews(self):
        """A Range request cuts the gzip member mid-stream; that must not fail."""
        from datasets.views import preview as preview_view

        csv_bytes = b"a,b\n" + b"".join(f"{i},{i}\n".encode() for i in range(50_000))
        payload = gzip.compress(csv_bytes)[: 64 * 1024]

        dataset = self._dataset("pilot_datasets/REA/REA.csv.gz")
        with patch.object(preview_view, "get_object_or_404", return_value=dataset), \
             patch.object(
                 preview_view, "build_minio_client",
                 return_value=self._client_returning(payload),
             ):
            response = preview_view.dataset_preview.__wrapped__(
                _anonymous_request(), 7
            )

        body = json.loads(response.content)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body["headers"], ["a", "b"])
        self.assertTrue(body["rows"])


class GzipDownloadTests(SimpleTestCase):
    def test_gz_download_is_served_as_opaque_bytes(self):
        """
        Never Content-Encoding: gzip — the browser would inflate it and save a
        .csv.gz file containing plain CSV.
        """
        from datasets.views import download as download_view

        dataset = Dataset(
            name="d", size_gb=1,
            data_file="pilot_datasets/REA/REA.csv.gz", bucket_name="datasets",
        )
        dataset.id = 7
        body = SimpleNamespace(read=lambda n: b"")
        with patch.object(download_view, "get_object_or_404", return_value=dataset), \
             patch.object(download_view, "build_minio_client") as mock_minio:
            mock_minio.return_value.get_object.return_value = {
                "Body": body, "ContentType": "binary/octet-stream", "ContentLength": 10,
            }
            response = download_view.dataset_download.__wrapped__(
                _anonymous_request(), 7
            )

        self.assertEqual(response["Content-Type"], "application/gzip")
        self.assertNotIn("Content-Encoding", response)
        self.assertIn("REA.csv.gz", response["Content-Disposition"])


class PilotProvisioningTests(SimpleTestCase):
    def test_run_notifies_dms_with_partner_not_minio_prefix(self):
        from datasets.views import run as run_view

        dataset = Dataset(
            name="RDN Pilot Data", size_gb=1, metadata={"pilot_partner": "RDN"}
        )
        dataset.id = 7
        # dataset_run now requires write access on the target project.
        project = SimpleNamespace(id=3, can_edit=lambda user: True)
        request = RequestFactory().post(
            "/", data=json.dumps({"project_id": 3}), content_type="application/json"
        )
        request.user = SimpleNamespace(pk=5, email="theo@example.com")

        with patch.object(run_view, "get_object_or_404", side_effect=[dataset, project]), \
             patch.object(run_view, "provision_pilot_dataset") as mock_pilot, \
             patch.object(run_view, "provision_user_datasets") as mock_regular, \
             patch.object(Dataset, "projects", create=True), \
             patch.object(run_view.settings, "JUPYTERHUB_URL", "https://hub.example.com"):
            response = run_view.dataset_run.__wrapped__.__wrapped__(request, 7)

        mock_pilot.assert_called_once_with(
            "theo@example.com", "RDN", "RDN Pilot Data"
        )
        mock_regular.assert_not_called()
        self.assertEqual(response.status_code, 200)


TUTORIAL_NAME = "SMART Building Energy Demand (Tutorial)"


def _user_dataset(name, *, published=True):
    """A user upload with a data file; published means public and approved."""
    return Dataset(
        name=name,
        size_gb=1,
        data_file=f"user_5/{name}/data.csv",
        publisher_id=5,
        visibility=published,
        status=Dataset.Status.APPROVED,
    )


class TutorialNotebookTests(SimpleTestCase):
    def test_tutorial_dataset_gets_no_notebook(self):
        """Its notebook is downloaded from the AI Models page, not copied with the data."""
        self.assertEqual(_user_dataset(TUTORIAL_NAME).provision_notebooks, [])


# PROVISION_NOTEBOOKS is empty now: the tutorial's notebook is downloaded from
# the AI Models page. The mechanism is tested with an entry of its own.
NOTEBOOK_DATASET = "Dataset with a notebook"
NOTEBOOKS = {NOTEBOOK_DATASET: ("example.ipynb",)}


@patch.dict("datasets.models.PROVISION_NOTEBOOKS", NOTEBOOKS)
class ProvisionNotebooksTests(SimpleTestCase):
    def test_published_dataset_gets_its_notebook(self):
        self.assertEqual(_user_dataset(NOTEBOOK_DATASET).provision_notebooks, ["example.ipynb"])

    def test_private_dataset_with_that_name_gets_none(self):
        self.assertEqual(_user_dataset(NOTEBOOK_DATASET, published=False).provision_notebooks, [])

    def test_other_dataset_gets_none(self):
        self.assertEqual(_user_dataset("my data").provision_notebooks, [])

    def _run(self, dataset, provision_result=None, expected_status=200):
        from datasets.views import run as run_view

        dataset.id = 7
        project = SimpleNamespace(id=3, can_edit=lambda user: True)
        request = RequestFactory().post(
            "/", data=json.dumps({"project_id": 3}), content_type="application/json"
        )
        request.user = SimpleNamespace(pk=5, email="theo@example.com")
        if provision_result is None:
            provision_result = {"datasets_provisioned": [], "notebooks_provisioned": [], "errors": []}
        with patch.object(run_view, "get_object_or_404", side_effect=[dataset, project]), \
             patch.object(run_view, "provision_user_datasets", return_value=provision_result) as mock_provision, \
             patch.object(Dataset, "projects", create=True) as mock_projects, \
             patch.object(run_view.settings, "JUPYTERHUB_URL", "https://hub.example.com"):
            response = run_view.dataset_run.__wrapped__.__wrapped__(request, 7)
        self.assertEqual(response.status_code, expected_status)
        self.mock_projects = mock_projects
        self.response = response
        return mock_provision

    def test_run_fails_when_the_server_reports_errors(self):
        """The server answers 200 with the failure in "errors": not loaded, not attached,
        and the MinIO prefix (with the owner's email) is not shown to the user."""
        with self.assertLogs("datasets.views.run", level="ERROR"):
            self._run(
                _user_dataset("my data"),
                provision_result={"datasets_provisioned": [], "errors": ["user_5/my data: empty in MinIO"]},
                expected_status=502,
            )
        self.mock_projects.add.assert_not_called()
        self.assertNotIn("user_5", self.response.content.decode())

    def test_run_attaches_the_dataset_on_success(self):
        self._run(_user_dataset("my data"))
        self.mock_projects.add.assert_called_once()

    def test_run_sends_the_dataset_notebook(self):
        mock_provision = self._run(_user_dataset(NOTEBOOK_DATASET))
        mock_provision.assert_called_once_with(
            "theo@example.com",
            {f"user_5/{NOTEBOOK_DATASET}": NOTEBOOK_DATASET},
            notebooks=["example.ipynb"],
        )

    def test_run_sends_empty_list_for_other_datasets(self):
        mock_provision = self._run(_user_dataset("my data"))
        self.assertEqual(mock_provision.call_args.kwargs["notebooks"], [])

    def test_client_sends_empty_list_by_default(self):
        from datasets.services import data_management_client as client

        with patch.object(client.requests, "post") as mock_post, \
             patch.object(client.settings, "DATA_MANAGEMENT_SERVER_URL", "https://dms", create=True), \
             patch.object(client.settings, "DATA_MANAGEMENT_SERVER_API_KEY", "k", create=True):
            client.provision_user_datasets("u@example.com", {"user_5/d": "d"})
        self.assertEqual(mock_post.call_args.kwargs["json"]["notebooks"], [])

    def test_client_returns_the_server_response(self):
        """The server lists failures in "errors" with a 200, so callers read the response."""
        from datasets.services import data_management_client as client

        response = MagicMock()
        response.json.return_value = {"notebooks_provisioned": ["n.ipynb"], "errors": []}
        with patch.object(client.requests, "post", return_value=response), \
             patch.object(client.settings, "DATA_MANAGEMENT_SERVER_URL", "https://dms", create=True), \
             patch.object(client.settings, "DATA_MANAGEMENT_SERVER_API_KEY", "k", create=True):
            result = client.provision_user_datasets("u@example.com", {}, notebooks=["n.ipynb"])
        self.assertEqual(result, {"notebooks_provisioned": ["n.ipynb"], "errors": []})

    def test_client_returns_empty_dict_without_json(self):
        from datasets.services import data_management_client as client

        response = MagicMock()
        response.json.side_effect = ValueError("no json")
        with patch.object(client.requests, "post", return_value=response), \
             patch.object(client.settings, "DATA_MANAGEMENT_SERVER_URL", "https://dms", create=True), \
             patch.object(client.settings, "DATA_MANAGEMENT_SERVER_API_KEY", "k", create=True), \
             self.assertLogs("datasets.services.data_management_client", level="WARNING"):
            result = client.provision_user_datasets("u@example.com", {"user_5/d": "d"})
        self.assertEqual(result, {})

    def test_client_returns_empty_dict_for_json_that_is_not_an_object(self):
        """Callers read the result with .get(): null or a list must not raise."""
        from datasets.services import data_management_client as client

        for payload in (None, ["n.ipynb"], "ok"):
            response = MagicMock()
            response.json.return_value = payload
            with self.subTest(payload=payload), \
                 patch.object(client.requests, "post", return_value=response), \
                 patch.object(client.settings, "DATA_MANAGEMENT_SERVER_URL", "https://dms", create=True), \
                 patch.object(client.settings, "DATA_MANAGEMENT_SERVER_API_KEY", "k", create=True), \
                 self.assertLogs("datasets.services.data_management_client", level="WARNING"):
                self.assertEqual(client.provision_user_datasets("u@example.com", {"user_5/d": "d"}), {})

    def test_run_does_not_show_the_request_error(self):
        """The request error names the data management server's internal address."""
        import requests
        from datasets.views import run as run_view

        dataset = _user_dataset("my data")
        dataset.id = 7
        project = SimpleNamespace(id=3, can_edit=lambda user: True)
        request = RequestFactory().post(
            "/", data=json.dumps({"project_id": 3}), content_type="application/json"
        )
        request.user = SimpleNamespace(pk=5, email="theo@example.com")
        error = requests.ConnectionError("http://172.17.0.1:6060/api/v1/provision/user refused")
        with patch.object(run_view, "get_object_or_404", side_effect=[dataset, project]), \
             patch.object(run_view, "provision_user_datasets", side_effect=error), \
             patch.object(Dataset, "projects", create=True) as mock_projects:
            response = run_view.dataset_run.__wrapped__.__wrapped__(request, 7)
        self.assertEqual(response.status_code, 502)
        self.assertEqual(json.loads(response.content), {"error": run_view.LOAD_ERROR})
        mock_projects.add.assert_not_called()
