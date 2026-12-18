import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ImproperlyConfigured
from django.core.mail import mail_admins
from django.http import Http404, JsonResponse, StreamingHttpResponse
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse
from django.views.decorators.http import require_POST
import requests

from accounts.services.tokens import user_has_realm_role
from core.services.object_storage import MinioUploadError, open_object_stream
from datasets.services import provision_user_datasets

logger = logging.getLogger(__name__)

# Keycloak realm role that grants access to the DeepTSF instance itself.
DEEPTSF_ACCESS_ROLE = 'inergy_admin'

# Phoenix theme colors used by the AI model cards/badges (var(--phoenix-<color>)).
ALLOWED_COLORS = {'primary', 'secondary', 'success', 'info', 'warning', 'danger', 'dark'}

ALLOWED_BADGES = {'available', 'request_access', 'coming_soon'}

# Bootstrap sizes of a card's modal (modal-<size>). Without modal_size it is xl, which the
# two-column layout of 'modes' needs.
ALLOWED_MODAL_SIZES = {'lg', 'xl'}

# Example notebooks of the tutorials (core/views/journeys.py). A card with `notebook` names
# one file, kept in this object storage bucket so that a new version needs no deployment, and
# gets "Load notebook" and "Download notebook" (ai_model_notebook_load/_download).
# One name serves three purposes, so keep them the same file name:
# - the object key in the bucket;
# - the file name of the download and of the copy in JupyterHub, which the code analysis
#   section of each notebook looks for when it packs itself into the ZIP;
# - the name under which the data management server looks the notebook up when it copies it
#   into the user's "notebooks" folder.
NOTEBOOK_BUCKET = 'notebooks'

# What each model does, for the AI Models Inventory chart on the dashboard. One category per model.
CATEGORY_LABELS = {
    'forecasting': 'Forecasting',
    'anomaly_detection': 'Anomaly Detection',
    'optimization': 'Economic Simulation',
}

AI_MODELS = [
    {
        'slug': 'smart-energy-optimiser',
        'name': 'PV Production Forecast',
        'description': 'Predicts solar power output from weather and plant configuration.',
        'category': 'forecasting',
        'details': "Estimates how much electricity a photovoltaic plant will produce over a given period, "
                   "and how that production splits between energy fed into the grid and energy self-consumed "
                   "on-site. It combines real and historical weather data with the plant's physical "
                   "characteristics (panel count, tilt, azimuth) to produce short-term (1-16 day), historical "
                   "baseline, and optimistic clear-sky forecasts.",
        'color': 'primary',
        'image': 'assets/img/ai-models/thumbs/pv-generation-forecasting.webp',
        'badge': 'available',
        'modal': True,
        'cta_url_name': 'engreen-antrodoco-dt',
        'getting_started': [
            'Select an existing REC station or define a new hypothetical plant (panels, power, tilt, orientation).',
            'Choose a consumption profile that reflects how the household typically uses energy.',
            'Select your simulation type and, for short-term forecast, set the number of days ahead.',
        ],
        'modes': [
            {'title': 'Short-term forecast', 'badge': '1-16 DAYS', 'badge_color': 'info',
             'description': 'Predicts daily and hourly production for the next 1-16 days using real weather '
                             'forecast data.'},
            {'title': 'Historical baseline', 'badge': '5-YEAR AVG', 'badge_color': 'warning',
             'description': 'Estimates the typical annual yield averaged over the last 5 years of observed '
                             'weather.'},
            {'title': 'Optimistic scenario', 'badge': 'CLEAR-SKY', 'badge_color': 'success',
             'description': 'Estimates the theoretical maximum annual yield under ideal clear-sky conditions.'},
        ],
        'after_simulation': "You'll see a summary of total production, energy fed into the grid, and "
                             "self-consumed energy — broken down by day, hour, or month depending on the "
                             "scenario.",
    },
    {
        'slug': 'renewable-generation-forecasting',
        'name': 'Renewable Generation Forecasting',
        'description': 'Forecasts wind and solar power output at the CEDER-CIEMAT microgrid.',
        'category': 'forecasting',
        'details': 'The Renewable Generation Forecasting Service is a CIEMAT node service, provided by the '
                   'EnergyPrediction application, that estimates wind and photovoltaic power output at the '
                   'CEDER-CIEMAT microgrid. It offers three complementary modes: 5-day weather-based '
                   'forecasting, real-time power calculation from live measurements, and a model comparator '
                   'that evaluates the multilag wind model against the base models.',
        'color': 'secondary',
        'image': 'assets/img/ai-models/thumbs/renewable-forecast.webp',
        'badge': 'available',
        'modal': True,
        'cta_url_name': 'ciemat-forecasting-dt',
        'getting_started': [
            'Choose a generation type: wind power (NED100 turbine model) or photovoltaic (Afrisol reference plant).',
            'Select a mode: 5-day forecast, real-time calculation, or model comparator.',
            'For the 5-day forecast, set a location within Spain; for the other modes, provide live sensor measurements.',
        ],
        'modes': [
            {'title': '5-Day Forecast', 'badge': '5 DAYS', 'badge_color': 'info',
             'description': 'Predicts wind or PV output over the next five days for a location, combining '
                             'Open-Meteo weather forecasts with a machine-learning correction model.'},
            {'title': 'Real-Time Calculation', 'badge': 'LIVE', 'badge_color': 'warning',
             'description': 'Calculates instantaneous wind or PV power output from live measurements, at '
                             '1-second, 1-minute or 5-minute resolution for wind.'},
            {'title': 'Model Comparator', 'badge': 'WIND ONLY', 'badge_color': 'success',
             'description': 'Evaluates the wind multilag model (1-second) against the base models (1-minute, '
                             '5-minute) using the same measurements.'},
        ],
        'after_simulation': "You'll see KPIs (total energy, peak power, generating hours) and a power output "
                             "chart, and you can export the results as JSON or save them to JupyterHub.",
    },
    {
        'slug': 'smart-building-forecasting',
        'name': 'Smart Building Forecasting',
        'description': 'Example notebook for the SMART Building Energy Demand (Tutorial) dataset.',
        'category': 'forecasting',
        'details': 'A ready-to-run Jupyter notebook that works with the SMART Building Energy Demand '
                   '(Tutorial) dataset of the Datasets page: it reads that dataset from your workspace, '
                   'so load the dataset into your project before you run it. The notebook trains three '
                   'models that forecast the electricity use of five homes one day ahead (a naive '
                   'baseline, a linear regression and a small neural network), logs each one as a run '
                   'in MLflow and prepares the robustness test and the code analysis of Trustworthiness '
                   'Assessments.',
        'details_heading': 'What this notebook does',
        'getting_started': [
            'In Datasets, load "SMART Building Energy Demand (Tutorial)" into your project.',
            'Choose "Load notebook": JupyterHub opens on it, in your "notebooks" folder. To keep a '
            'copy on your computer, choose "Download notebook" instead.',
            'Follow the Quick start guide, which runs the notebook step by step.',
        ],
        'color': 'info',
        'badge': 'available',
        'image': 'assets/img/ai-models/thumbs/smart-building-forecasting.webp',
        'modal': True,
        'modal_size': 'lg',
        'notebook': 'smart_building_forecasting.ipynb',
    },
    {
        # The notebook holds no BER data, so it is offered to everyone; it reads the dataset
        # only once the user has loaded it into a project. The dataset itself is shown only to
        # users who accepted the current Terms of Service (settings.TERMS_GATED_PILOTS).
        'slug': 'ber-startup',
        'name': 'BER Start-up',
        'description': 'Example notebook that predicts the start-up of BER\'s PEM electrolyzer.',
        'category': 'forecasting',
        # The dataset's name on the production VM; keep in step with step 2 of the BER journey
        # (core/views/journeys.py).
        'details': 'A ready-to-run Jupyter notebook for the dataset "Hydrogen Testing Platform: PEM '
                   'Electrolyser Operations & Faults" of the Datasets page, the measured history of '
                   'BER\'s 14 kW PEM electrolyzer in Genova. It predicts how long the '
                   'electrolyzer takes to reach full power after a start, and how much energy that uses, '
                   'from the conditions at the start. It scores four models on BER\'s past start-ups (the '
                   'mean, BER\'s own model, a general model pre-trained on simulated electrolyzers and the '
                   'same model fine-tuned on BER data), logs each one in MLflow, writes the experiment file '
                   'of a BER Experiment Request, compares the models with the measured run and prepares '
                   'the robustness test and the code analysis of Trustworthiness Assessments.',
        'details_heading': 'What this notebook does',
        'getting_started': [
            'In Datasets, load "Hydrogen Testing Platform: PEM Electrolyser Operations & Faults" into your project.',
            'Choose "Load notebook": JupyterHub opens on it, in your "notebooks" folder. To keep a '
            'copy on your computer, choose "Download notebook" instead.',
            'Follow the "Test a model on a real electrolyzer start-up" tutorial, which runs the notebook '
            'step by step.',
        ],
        'color': 'warning',
        'badge': 'available',
        'image': 'assets/img/digital_twins/thumbs/BER.webp',
        'modal': True,
        'modal_size': 'lg',
        'notebook': 'ber_startup_J2.ipynb',
    },
    {
        # The notebook needs no dataset: it reads the results of the user's own runs of the
        # RDN Grid Simulation (digitaltwins/rdn), copied to JupyterHub with "Open in JupyterHub".
        'slug': 'rdn-grid-frequency',
        'name': 'RDN Grid Frequency',
        'description': 'Example notebook that gives early warning of frequency excursions on RDN\'s '
                       'transmission grid twin.',
        'category': 'anomaly_detection',
        'details': 'A ready-to-run Jupyter notebook for the Grid Simulation service of RDN\'s digital twin '
                   'of the Portuguese transmission grid. From the first 1.5 seconds of grid frequency after '
                   'a power change, it predicts whether frequency will leave its safe band in the seconds '
                   'that follow. It writes the power changes of a Grid Simulation request, scores three '
                   'detectors on one grid section (a rule based on the rate of change of frequency, a '
                   'general model pre-trained on simulated power systems and the same model fine-tuned on '
                   'that section), logs each one in MLflow, tests the frozen detectors on another section '
                   'and prepares the robustness test and the code analysis of Trustworthiness Assessments.',
        'details_heading': 'What this notebook does',
        'getting_started': [
            'Choose "Load notebook": JupyterHub opens on it, in your "notebooks" folder. To keep a '
            'copy on your computer, choose "Download notebook" instead.',
            'Follow the "Early warning of frequency excursions on a transmission grid twin" tutorial, '
            'which runs the notebook step by step and requests the Grid Simulation runs it needs.',
        ],
        'color': 'primary',
        'badge': 'available',
        'image': 'assets/img/digital_twins/thumbs/RDN.webp',
        'modal': True,
        'modal_size': 'lg',
        'notebook': 'rdn_frequency_J2.ipynb',
    },
    {
        'slug': 'fair-dynamic-pricing',
        'name': 'Fair Dynamic Pricing',
        'description': 'Economically evaluates different energy consumption and sharing scenarios within the REC.',
        'category': 'optimization',
        'details': 'Supports the assessment of the economic effects of different consumption patterns, shared '
                   'energy levels and incentive-related scenarios, helping to evaluate how pricing or '
                   'behavioural strategies may affect REC performance.',
        'color': 'info',
        'image': 'assets/img/ai-models/thumbs/fair-dynamic-pricing.webp',
        'badge': 'coming_soon',
        'modal': False,
    },
    {
        'slug': 'predictive-maintenance-monitoring',
        'name': 'Predictive Maintenance Monitoring',
        'description': 'Detects anomalous operating patterns in monitored photovoltaic plants.',
        'category': 'anomaly_detection',
        'details': 'Identifies abnormal operating hours and supports the interpretation of possible local asset '
                   'issues, such as communication losses, abnormal inverter behaviour, shading, degradation or '
                   'battery-related effects.',
        'color': 'success',
        'image': 'assets/img/ai-models/thumbs/predictive-maintenance-monitoring.webp',
        'badge': 'coming_soon',
        'modal': False,
    },
    {
        'slug': 'deeptsf',
        'name': 'DeepTSF',
        'description': 'Deep learning-based time series forecasting for energy data.',
        'category': 'forecasting',
        'color': 'dark',
        'image': 'assets/img/ai-models/thumbs/deeptsf.webp',
        'badge': 'request_access',
        'request_access': True,
        'detail_url_name': 'deeptsf_detail',
    },
    {
        'slug': 'tirex',
        'name': 'TiRex',
        'description': 'Zero-shot time series forecasting model built on the xLSTM architecture.',
        'category': 'forecasting',
        'color': 'primary',
        'image': 'assets/img/ai-models/thumbs/tirex.webp',
        'badge': 'coming_soon',
        'cta_url': 'https://tirex.energy-guard.eu/docs',
        'cta_label': 'View API Docs',
        'cta_external': True,
        'detail_url_name': 'tirex_detail',
    },
]


def _validate_ai_models(models):
    seen_slugs = set()
    for model in models:
        slug = model.get('slug')
        if not slug or slug in seen_slugs:
            raise ImproperlyConfigured(f"AI_MODELS has a missing or duplicate slug: {slug!r}")
        seen_slugs.add(slug)

        color = model.get('color')
        if color not in ALLOWED_COLORS:
            raise ImproperlyConfigured(
                f"AI_MODELS['{slug}'] has an invalid color {color!r}; must be one of {sorted(ALLOWED_COLORS)}"
            )

        category = model.get('category')
        if category not in CATEGORY_LABELS:
            raise ImproperlyConfigured(
                f"AI_MODELS['{slug}'] has an invalid category {category!r}; "
                f"must be one of {sorted(CATEGORY_LABELS)}"
            )

        badge = model.get('badge')
        if badge not in ALLOWED_BADGES:
            raise ImproperlyConfigured(
                f"AI_MODELS['{slug}'] has an invalid badge {badge!r}; must be one of {sorted(ALLOWED_BADGES)}"
            )

        # The badge is a hand-set label - keep it honest about what the card actually does.
        if model.get('request_access') and badge != 'request_access':
            raise ImproperlyConfigured(
                f"AI_MODELS['{slug}'] sets request_access=True but badge is {badge!r}, not 'request_access'"
            )
        if badge == 'request_access' and not model.get('request_access'):
            raise ImproperlyConfigured(
                f"AI_MODELS['{slug}'] has badge='request_access' but request_access is not set"
            )
        # Having a cta_url_name/cta_url alone isn't enough: without 'modal' or 'detail_url_name'
        # the card renders as an inert div (see ai-models.html) - nothing ever surfaces the link.
        has_detail_link = bool(model.get('detail_url_name'))
        has_modal_cta = bool(model.get('modal')) and bool(
            model.get('cta_url_name') or model.get('cta_url') or model.get('notebook')
        )
        if badge == 'available' and not (has_detail_link or has_modal_cta):
            raise ImproperlyConfigured(
                f"AI_MODELS['{slug}'] has badge='available' but isn't actually reachable: "
                f"needs detail_url_name, or modal=True plus cta_url_name/cta_url"
            )
        if badge == 'request_access' and not (has_detail_link or model.get('modal')):
            raise ImproperlyConfigured(
                f"AI_MODELS['{slug}'] has badge='request_access' but isn't actually reachable: "
                f"needs detail_url_name (with a hand-built request form) or modal=True"
            )

        # The modal shows the load button next to the footer's main action, so a card with
        # load_url_name needs one (a cta), or the footer would also say "Coming soon".
        if model.get('load_url_name') and not (model.get('modal') and (model.get('cta_url_name') or model.get('cta_url'))):
            raise ImproperlyConfigured(
                f"AI_MODELS['{slug}'] sets load_url_name, which needs modal=True and a cta_url_name/cta_url"
            )

        # The notebook buttons replace the footer's main action and the load button.
        if model.get('notebook') and not model.get('modal'):
            raise ImproperlyConfigured(f"AI_MODELS['{slug}'] sets notebook, which needs modal=True")
        if model.get('notebook') and (model.get('cta_url_name') or model.get('cta_url') or model.get('load_url_name')):
            raise ImproperlyConfigured(
                f"AI_MODELS['{slug}'] sets notebook together with cta_url_name/cta_url/load_url_name; "
                f"notebook brings its own Load and Download buttons"
            )
        notebook = model.get('notebook')
        if notebook is not None and (not isinstance(notebook, str) or not notebook.endswith('.ipynb') or '/' in notebook):
            raise ImproperlyConfigured(f"AI_MODELS['{slug}'] has an invalid notebook {notebook!r}: a .ipynb file name")

        modal_size = model.get('modal_size', 'xl')
        if modal_size not in ALLOWED_MODAL_SIZES:
            raise ImproperlyConfigured(
                f"AI_MODELS['{slug}'] has an invalid modal_size {modal_size!r}; "
                f"must be one of {sorted(ALLOWED_MODAL_SIZES)}"
            )

        cta_url = model.get('cta_url')
        if cta_url and not cta_url.startswith('http'):
            raise ImproperlyConfigured(f"AI_MODELS['{slug}'] has a malformed cta_url: {cta_url!r}")

        if model.get('modal') and model.get('detail_url_name'):
            raise ImproperlyConfigured(
                f"AI_MODELS['{slug}'] sets both 'modal' and 'detail_url_name'; a card can only do one "
                f"of these on click, and detail_url_name silently wins - pick one"
            )


_validate_ai_models(AI_MODELS)

# Card slug -> notebook file name, for the notebook views.
NOTEBOOKS = {model['slug']: model['notebook'] for model in AI_MODELS if model.get('notebook')}


@login_required
def ai_models(request):
    has_deeptsf_access = user_has_realm_role(request.user, DEEPTSF_ACCESS_ROLE)
    models = []
    for model in AI_MODELS:
        model = dict(model)
        cta_url_name = model.pop('cta_url_name', None)
        if cta_url_name:
            try:
                model['cta_url'] = reverse(cta_url_name)
            except NoReverseMatch:
                logger.exception(
                    "AI model '%s' references an unknown URL name '%s'; hiding its workspace link",
                    model['slug'], cta_url_name,
                )

        load_url_name = model.pop('load_url_name', None)
        if load_url_name:
            try:
                model['load_url'] = reverse(load_url_name)
            except NoReverseMatch:
                logger.exception(
                    "AI model '%s' references an unknown URL name '%s'; hiding its load button",
                    model['slug'], load_url_name,
                )

        if model.get('notebook'):
            model['load_url'] = reverse('ai_model_notebook_load', args=[model['slug']])
            model['load_label'] = 'Load notebook'
            model['cta_url'] = reverse('ai_model_notebook_download', args=[model['slug']])
            model['cta_label'] = 'Download notebook'
            model['cta_download'] = True

        detail_url_name = model.pop('detail_url_name', None)
        if detail_url_name:
            try:
                model['detail_url'] = reverse(detail_url_name)
            except NoReverseMatch:
                logger.exception(
                    "AI model '%s' references an unknown URL name '%s'; hiding its detail page link",
                    model['slug'], detail_url_name,
                )

        # detail_url takes priority: a card either opens a modal or links to a page, not both.
        model['has_modal'] = bool(model.get('modal')) and not model.get('detail_url')
        model.setdefault('compact', False)

        # Users who already hold the role don't need to request access (same check as deeptsf_detail).
        if model['slug'] == 'deeptsf' and has_deeptsf_access:
            model['badge'] = 'available'
        models.append(model)

    return render(request, 'core/ai-models.html', {
        'show_sidebar': True,
        'active_navbar_page': 'ai_models',
        'ai_models': models,
    })


@login_required
def deeptsf_detail(request):
    return render(request, 'core/deeptsf-detail.html', {
        'show_sidebar': True,
        'active_navbar_page': 'ai_models',
        'has_deeptsf_access': user_has_realm_role(request.user, DEEPTSF_ACCESS_ROLE),
        'deeptsf_url': settings.DEEPTSF_URL,
    })


@login_required
def tirex_detail(request):
    model = next(m for m in AI_MODELS if m['slug'] == 'tirex')
    return render(request, 'core/tirex-detail.html', {
        'show_sidebar': True,
        'active_navbar_page': 'ai_models',
        'cta_url': model.get('cta_url'),
        'cta_label': model.get('cta_label'),
    })


def _notebook_of(slug):
    notebook = NOTEBOOKS.get(slug)
    if notebook is None:
        raise Http404
    return notebook


@login_required
def download_ai_model_notebook(request, slug):
    notebook = _notebook_of(slug)
    try:
        body, content_length = open_object_stream(bucket_name=NOTEBOOK_BUCKET, object_key=notebook)
    except MinioUploadError:
        logger.exception("Could not read the notebook %s/%s from object storage", NOTEBOOK_BUCKET, notebook)
        # A page, not an error body: the link is followed as a normal navigation, so the user
        # lands back on AI Models with the message instead of on a bare error.
        messages.error(request, "The notebook could not be downloaded. Please try again later.")
        return redirect('ai_models')

    def _stream():
        try:
            yield from body.iter_chunks()
        finally:
            body.close()

    response = StreamingHttpResponse(_stream(), content_type='application/x-ipynb+json')
    response['Content-Disposition'] = f'attachment; filename="{notebook}"'
    if content_length is not None:
        response['Content-Length'] = content_length
    return response


def _notebook_loaded(user, notebook):
    """Ask the data management server for `notebook`; True only on a clear success.

    The server answers 200 even when a notebook fails and lists it in "errors". It always
    sends "notebooks_provisioned", empty when the user already had the notebook (their copy
    is kept), so a response without it, such as the {} of a non-JSON answer, is not a success.
    """
    try:
        # JupyterHub identifies users by email (OAuth), as in datasets.views.run
        result = provision_user_datasets(user.email, {}, notebooks=[notebook])
    except requests.RequestException:
        return False  # already logged by provision_user_datasets
    if result.get('errors') or 'notebooks_provisioned' not in result:
        logger.error("Provision of notebook %s for user %s failed: %s", notebook, user.pk, result)
        return False
    return True


@login_required
def load_ai_model_notebook(request, slug):
    """Copy the card's notebook into the user's JupyterHub "notebooks" folder and open it
    there. A copy the user already has is kept, with their edits."""
    # Only the modal's form loads the notebook. A GET, such as the return from the login page
    # after the session expired, goes back to AI Models, where the user can choose Load again.
    notebook = _notebook_of(slug)
    if request.method != 'POST':
        return redirect('ai_models')

    if not _notebook_loaded(request.user, notebook):
        messages.error(request, "The notebook could not be loaded into JupyterHub. Please try again later.")
        return redirect('ai_models')

    jupyterhub_url = settings.JUPYTERHUB_URL.rstrip('/')
    return redirect(f"{jupyterhub_url}/user/{request.user.email}/lab/tree/notebooks/{notebook}")


@login_required
@require_POST
def request_ai_model_access(request):
    slug = request.POST.get('model_slug', '')
    model = next((m for m in AI_MODELS if m['slug'] == slug), None)
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    if model is None or not model.get('request_access'):
        if is_ajax:
            return JsonResponse({'success': False, 'message': "Unknown AI model."}, status=400)
        messages.error(request, "Unknown AI model.")
        return redirect('ai_models')

    user_name = request.user.get_full_name() or request.user.email
    try:
        mail_admins(
            subject=f"[EnergyGuard] Access request for {model['name']}",
            message=(
                f"{user_name} ({request.user.email}) has requested access to "
                f"the AI model '{model['name']}' on EnergyGuard.\n\n"
                f"Team: {getattr(getattr(request.user, 'profile', None), 'team', None) or 'N/A'}"
            ),
        )
        success_message = f"Your request for access to {model['name']} has been sent to the admins."
        if is_ajax:
            return JsonResponse({'success': True, 'message': success_message})
        messages.success(request, success_message)
    except Exception:
        logger.exception("Failed to send access request email for model %s from user %s", slug, request.user.email)
        error_message = "Could not send your access request. Please try again later."
        if is_ajax:
            return JsonResponse({'success': False, 'message': error_message}, status=502)
        messages.error(request, error_message)

    return redirect('ai_models')
