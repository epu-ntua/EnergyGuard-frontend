"""BER experiment requests, from the requester's side: submit, list, follow, view results."""

import hashlib
import json
import logging

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from digitaltwins.common import check_rate_limit, dt_render
from digitaltwins.models import BerExperimentRequest
from digitaltwins.services.jupyterhub_export import remove_exports

from ..exports import ber_source_prefix
from ..services import requests as ber_requests
from ..services.requests import SubmissionLimitError
from ..services.results import BER_SIGNAL_INFO, get_ber_results
from ..services.validation import setpoint_ranges, validate_ber_submission
from .shared import PAGE_SIZE, result_file_response

logger = logging.getLogger(__name__)

BER_VALIDATION_CHECKS = [
    'Valid JSON format',
    'Required commands present',
    'Time values are progressive',
    'Control mode is valid',
    'Regeneration mode is valid',
    'Electrolyzer unit and start condition chosen',
    'Setpoints within the range of the chosen unit',
    'Total experiment duration does not exceed 8 hours (28.800 seconds)',
]

BER_SAMPLE_JSON = """[
    {
        "time": 0,
        "command": "set_control_mode",
        "value": "amp"
    },
    {
        "time": 1,
        "command": "set_regen_mode",
        "value": "instant"
    },
    {
        "time": 60,
        "command": "change_setpoint",
        "value": "20"
    },
    {
        "time": 300,
        "command": "change_setpoint",
        "value": "40"
    }
]"""

# Lower than the default: each submission notifies the real BER lab team by email,
# unlike a typical simulate call.
_SUBMIT_RATE_LIMIT = 5
_SUBMIT_RATE_WINDOW = 60

# A client retry (lost/ambiguous response) within this window, with the exact same
# validated content from the same user, returns the original request instead of
# creating a duplicate row and a duplicate BER notification email.
_SUBMIT_DEDUP_WINDOW_SECONDS = 30
_SUBMISSION_IN_PROGRESS = 0  # dedup value until the request exists (never a real pk)


def _submit_dedup_key(user_id, cleaned):
    digest = hashlib.sha256(json.dumps(cleaned, sort_keys=True).encode()).hexdigest()
    return f'ber_submit_dedup_{user_id}_{digest}'


@login_required
def ber_hydrogen_dt(request):
    return dt_render(request, 'digitaltwins/ber/workspace.html',
                     validation_checks=BER_VALIDATION_CHECKS, sample_json=BER_SAMPLE_JSON,
                     units=setpoint_ranges(), starts=BerExperimentRequest.Start.choices)


@login_required
def ber_hydrogen_documentation(request):
    return dt_render(request, 'digitaltwins/ber/documentation.html', sample_json=BER_SAMPLE_JSON,
                     units=setpoint_ranges())


@login_required
@require_POST
def ber_experiment_submit(request):
    if not check_rate_limit(request.user.pk, 'ber_experiment', _SUBMIT_RATE_LIMIT, _SUBMIT_RATE_WINDOW):
        return JsonResponse({'error': 'Too many requests. Please wait before submitting another experiment.'}, status=429)

    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, ValueError):
        return JsonResponse({'error': 'Invalid request body.'}, status=400)

    cleaned, error = validate_ber_submission(body)
    if error:
        return JsonResponse({'error': error}, status=400)

    # cache.add claims the key atomically, so of two identical submissions arriving
    # together only one creates a request; the other gets that one back.
    dedup_key = _submit_dedup_key(request.user.pk, cleaned)
    if not cache.add(dedup_key, _SUBMISSION_IN_PROGRESS, timeout=_SUBMIT_DEDUP_WINDOW_SECONDS):
        existing_request = BerExperimentRequest.objects.filter(pk=cache.get(dedup_key) or 0).first()
        if existing_request is not None:
            return JsonResponse(
                {'requestId': existing_request.pk, 'status': existing_request.status}, status=202,
            )
        return JsonResponse({'error': 'This experiment is already being submitted.'}, status=409)

    try:
        experiment_request = ber_requests.submit_request(
            request.user, cleaned['experiment'], unit=cleaned['unit'], start=cleaned['start'],
        )
    except SubmissionLimitError as exc:
        cache.delete(dedup_key)  # nothing was created: a later retry must not be blocked
        return JsonResponse({'error': str(exc)}, status=429)
    except Exception:
        cache.delete(dedup_key)
        raise
    cache.set(dedup_key, experiment_request.pk, timeout=_SUBMIT_DEDUP_WINDOW_SECONDS)

    return JsonResponse(
        {'requestId': experiment_request.pk, 'status': experiment_request.status}, status=202,
    )


@login_required
def ber_hydrogen_runs(request):
    experiment_requests = BerExperimentRequest.objects.filter(user=request.user, hidden_by_user_at__isnull=True).order_by('-created_at')
    paginator = Paginator(experiment_requests, PAGE_SIZE)
    page_obj = paginator.get_page(request.GET.get('page'))
    return dt_render(request, 'digitaltwins/ber/requests.html', page_obj=page_obj)


def _render_results(request, experiment_request):
    def _unavailable(message):
        return dt_render(
            request, 'digitaltwins/ber/request-detail.html',
            experiment_request=experiment_request, result_error=message,
        )

    if not experiment_request.result_key:
        return _unavailable('This experiment has been completed, but its result file is not available yet.')

    # Never parses here: a ~500 MB file is built in the qcluster (the failures are
    # logged there), and this page shows its progress until it is cached.
    results = get_ber_results(experiment_request)
    if results.unreadable:
        return _unavailable('The result file for this experiment could not be read. Please contact the BER laboratory team.')
    if results.storage_failed:
        return _unavailable('The results could not be loaded right now. Please try again later.')
    if results.build_failed:
        return _unavailable(
            'Something went wrong while preparing the results. The error has been logged '
            'for the platform team. Please try again later.'
        )
    if results.context is None:
        return dt_render(
            request, 'digitaltwins/ber/request-detail.html',
            experiment_request=experiment_request, results_preparing=True,
        )

    return dt_render(
        request, 'digitaltwins/ber/results.html',
        experiment_request=experiment_request, signal_info=BER_SIGNAL_INFO, **results.context,
    )


@login_required
def ber_hydrogen_request_detail(request, request_id):
    experiment_request = get_object_or_404(BerExperimentRequest, pk=request_id, user=request.user)
    if experiment_request.status == BerExperimentRequest.Status.COMPLETED:
        return _render_results(request, experiment_request)
    return dt_render(
        request, 'digitaltwins/ber/request-detail.html', experiment_request=experiment_request,
    )


@login_required
def ber_hydrogen_request_result_download(request, request_id):
    """Stream the requester's own completed result file."""
    experiment_request = get_object_or_404(
        BerExperimentRequest, pk=request_id, user=request.user, status=BerExperimentRequest.Status.COMPLETED,
    )
    return result_file_response(experiment_request)


@login_required
@require_POST
def ber_hydrogen_request_cancel(request, request_id):
    """Requester withdraws a pending request; BER staff are notified so they don't run it."""
    experiment_request = get_object_or_404(BerExperimentRequest, pk=request_id, user=request.user)
    # If BER decided it a moment earlier, the decision stands and the page shows it.
    ber_requests.cancel_request(experiment_request)
    return redirect('ber-hydrogen-request-detail', request_id=experiment_request.pk)


@login_required
@require_POST
def ber_hydrogen_request_hide(request, request_id):
    """Requester removes a finished request from their own list. BER staff still see it,
    with its result file; the requester's own JupyterHub copies of it are removed."""
    experiment_request = get_object_or_404(BerExperimentRequest, pk=request_id, user=request.user)
    if ber_requests.hide_request(experiment_request):
        remove_exports(user_id=request.user.pk, source_prefix=ber_source_prefix(experiment_request.pk))
    return redirect('ber-hydrogen-runs')


@login_required
def ber_hydrogen_request_status(request, request_id):
    experiment_request = get_object_or_404(BerExperimentRequest, pk=request_id, user=request.user)
    return JsonResponse({'status': experiment_request.status})
