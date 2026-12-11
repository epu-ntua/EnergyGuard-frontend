import logging
from collections.abc import Iterable
from urllib.parse import quote

import requests
from django.conf import settings

logger = logging.getLogger(__name__)


def _headers() -> dict[str, str]:
    return {
        "X-API-Key": settings.DATA_MANAGEMENT_SERVER_API_KEY,
        "Content-Type": "application/json",
    }


def _base_url() -> str:
    return settings.DATA_MANAGEMENT_SERVER_URL


def provision_user_datasets(
    username: str, datasets: dict[str, str], notebooks: Iterable[str] = ()
) -> dict:
    """
    POST /api/v1/provision/user

    datasets: {minio_prefix: local_name}
    notebooks: notebook file names the server copies into the user's
    "notebooks" folder (see Dataset.provision_notebooks). A notebook the user
    already has is kept as it is: force_notebook_refresh is left at false.

    Returns the server's response. The server answers 200 even when a dataset or
    notebook fails, and lists the failures in "errors", so a caller that needs
    the outcome must read it. A response that is not a JSON object is logged
    and returned as {}.
    """
    try:
        response = requests.post(
            f"{_base_url()}/api/v1/provision/user",
            headers=_headers(),
            json={
                "username": username,
                "datasets": datasets,
                "notebooks": list(notebooks),
            },
            timeout=30,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        logger.error("JupyterHub provision failed for user %s: %s", username, exc)
        raise
    try:
        result = response.json()
    except ValueError:
        result = None
    # Callers read it with .get(): null, a list or a bare string would raise
    if not isinstance(result, dict):
        logger.warning("JupyterHub provision for user %s returned no JSON object", username)
        return {}
    return result


def provision_pilot_dataset(
    username: str, partner: str, dataset_local_name: str
) -> None:
    """
    POST /api/v1/provision/pilot

    Pilot datasets have no MinIO object to copy, so provisioning works the other
    way round from provision_user_datasets: the dashboard only announces which
    partner's data the user wants, and the data management server pulls it out
    of the data lake itself and writes it into the user's datasets folder.
    """
    try:
        response = requests.post(
            f"{_base_url()}/api/v1/provision/pilot",
            headers=_headers(),
            json={
                "username": username,
                "partner": partner.upper(),
                "dataset_name": dataset_local_name,
            },
            timeout=30,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        logger.error(
            "Pilot provision failed for user %s (partner %s): %s",
            username,
            partner,
            exc,
        )
        raise


def delete_dataset_cache(username: str, dataset_local_name: str) -> None:
    """
    DELETE /api/v1/datasets/cache/{username}/{dataset_local_name}
    """
    encoded_username = quote(str(username), safe="")
    encoded_name = quote(str(dataset_local_name), safe="")
    try:
        response = requests.delete(
            f"{_base_url()}/api/v1/datasets/cache/{encoded_username}/{encoded_name}",
            headers=_headers(),
            timeout=15,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        logger.error(
            "Cache delete failed for dataset '%s' (user %s): %s",
            dataset_local_name,
            username,
            exc,
        )
        raise
