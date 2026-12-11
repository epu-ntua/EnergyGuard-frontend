import json
import logging

import requests
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_POST

from projects.models import Project
from ..services import provision_pilot_dataset, provision_user_datasets
from ..models import Dataset

logger = logging.getLogger(__name__)

# Shown in the Load in Project modal. The details stay in the log: the request error
# names the data management server's internal address, and the server's "errors"
# name the MinIO prefix, which holds the dataset owner's email.
LOAD_ERROR = "The dataset could not be loaded into JupyterHub. Please try again later."


@login_required
@require_POST
def dataset_run(request, dataset_id):
    dataset = get_object_or_404(Dataset.objects.visible_to(request.user), pk=dataset_id)

    try:
        body = json.loads(request.body)
        project_id = body.get("project_id")
    except (ValueError, KeyError):
        return JsonResponse({"error": "Invalid request body."}, status=400)

    if not project_id:
        return JsonResponse({"error": "project_id is required."}, status=400)

    # dataset.projects.add() below writes to the project, so read access to a
    # public project is not enough - without this any user could attach any
    # dataset to anyone's project.
    project = get_object_or_404(Project, pk=project_id)
    if not project.can_edit(request.user):
        return JsonResponse({"error": "You do not have permission to use this project."}, status=403)

    # JupyterHub identifies users by email (OAuth), so the provision server
    # must use the email as the username to land files in the right directory.
    jupyterhub_username = request.user.email
    dataset_local_name = dataset.name or f"dataset_{dataset.id}"

    partner = dataset.pilot_partner
    if partner:
        # Pilot data lives in the data lake, not MinIO. We only tell the data
        # management server which partner to fetch; it does the download itself.
        try:
            provision_pilot_dataset(jupyterhub_username, partner, dataset_local_name)
        except requests.RequestException:
            # Already logged by provision_pilot_dataset
            return JsonResponse({"error": LOAD_ERROR}, status=502)
    else:
        if not dataset.data_file:
            return JsonResponse({"error": "This dataset has no data file."}, status=400)

        # data_file is stored as "user_<owner>/<dataset_name>/<filename>".
        # The provision server expects the key in the form "user_<owner>/<dataset_name>".
        minio_prefix = "/".join(dataset.data_file.split("/")[:-1])

        try:
            result = provision_user_datasets(
                jupyterhub_username,
                {minio_prefix: dataset_local_name},
                notebooks=dataset.provision_notebooks,
            )
        except requests.RequestException:
            # Already logged by provision_user_datasets
            return JsonResponse({"error": LOAD_ERROR}, status=502)
        # The server answers 200 even when the dataset fails to download or is
        # empty in MinIO, and lists it in "errors"
        if result.get("errors"):
            logger.error(
                "Provision of dataset %s for user %s reported errors: %s",
                dataset.id, request.user.pk, result["errors"],
            )
            return JsonResponse({"error": LOAD_ERROR}, status=502)

    dataset.projects.add(project)

    jupyterhub_url = settings.JUPYTERHUB_URL.rstrip("/")
    redirect_url = f"{jupyterhub_url}/user/{jupyterhub_username}/lab"

    return JsonResponse({"redirect_url": redirect_url})
