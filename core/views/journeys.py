"""Guided journeys: the Guides of the documentation.

Documentation only: a journey lists the steps to follow and links to the pages where
each one is done. Nothing is tracked.

All journeys are listed on one page, Guides, under the `group` of GROUPS each belongs
to: an end-to-end journey is a complete walkthrough on sample data for someone learning
the platform, a how-to guide covers one task for someone who already knows what they
want to do, and reference is material to look up when needed.

A journey can open with a `scenario`: one or two sentences about a persona and what they
want to achieve. `icon` is its FontAwesome icon.

The order of JOURNEYS is the order of the cards within each group. Each journey suggests
the next one of its group as its next journey, and the last one of a group leads on to
the next group of the Guides page.

Each step has a title, a short `body` (one paragraph per item), `optional` when the
journey works without it, an optional `link` to
the page where the step is done (`url_name` and optional `kwargs`, reversed when the
page is shown), an optional `code` sample, optional `images` (screenshots: `src` under
static/, `alt` and a short `caption`), an optional `notebook` naming the section of the
journey's notebook that goes with the step, and an optional `result` saying what the user
sees afterwards.

A journey done in parts, such as one that waits days for an experiment in between, gives
the first step of each part a `part`: its `label` ("Part A"), `title` and an optional
`duration`. A heading for the part is shown above that step, and the steps keep one
numbering across the parts.

A body paragraph can link inline: `[text](journey:<slug>)` links to another journey,
`[text](<url_name>)` to a page of the platform, and `**text**` is shown in bold. The rest
of the text is escaped.

Only the steps are numbered. Whatever is not a step of the flow goes in optional fields
outside the numbered list: `intro` (paragraphs above the steps), `limitations` (a list
shown above the steps under "Limitations"), `reference` (a code block of commands at a
glance, above the steps), `extras` (tasks with no fixed order, shown after the steps
under "More you can do", each with a title, a `body` and an optional `code`) and `notes`
(a list shown last, under "Good to know"). Their paragraphs link inline like the steps'
do; `reference` is code, so the template reads it from the journey as it is.

A journey that is reference material rather than a flow of steps, such as a user guide
with tables, gives a `template` instead of `steps`: its page keeps the header and the
"Up next" card of core/journey-detail.html and fills the journey_body block of that
template with its own content. Its card says no number of steps.

"On this page" (core/partials/doc-toc.html, static/assets/js/doc-toc.js) lists every
element of a journey page with an id and a data-toc-label, and shows on xl screens when
the page is longer than two screens. journey-detail.html labels the parts, the steps,
"More you can do" and "Good to know". A journey with its own template labels its own sections, or it
has no pane. Its journey_column and journey_toc blocks are set together, so that the
two columns add up to 12 (core/guides/robustness.html: col-xl-9 and col-xl-3).

_validate_journeys checks the fields when the module is imported: an unknown field, a
paragraph field that is not a list of strings, or a link to an unknown journey stops
the start-up.
"""

import logging
import re

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ImproperlyConfigured
from django.http import Http404
from django.shortcuts import render
from django.template import TemplateDoesNotExist
from django.template.loader import get_template
from django.urls import NoReverseMatch, reverse
from django.utils.html import escape, format_html
from django.utils.safestring import mark_safe
from django.utils.text import slugify

logger = logging.getLogger(__name__)

JOURNEYS = [
    # The quick start follows the example notebook smart_building_forecasting.ipynb, which users
    # download from the AI Models page (core/views/ai_models.py, the card's notebook), and the
    # "SMART Building Energy Demand (Tutorial)" dataset. Its section numbers, settings, run
    # names and file names are the notebook's: keep this text in step with each new version.
    {
        'slug': 'quick-start',
        'group': 'journeys',
        'title': 'Quick start: your first forecasting model',
        'summary': 'Bring your own forecasting model, or start from an example notebook that is ready to '
                   'run, and take it through the platform: train it on a dataset, track and compare its '
                   'runs in MLflow, register the best one and test its robustness.',
        'scenario': (
            'Sam is new to the platform. Sam wants to see how a forecast of a building\'s energy use is '
            'trained, tracked and checked on EnergyGuard. Sam can bring their own model or, without '
            'one, start from the example notebook made for the tutorial dataset.'
        ),
        'intro': [
            'The steps follow the example notebook. If you have your own model, follow the same steps '
            'with your own notebook: each step says what changes. Your notebook runs under the same '
            'limitations, listed below, and '
            '[Your own Python environments and kernels](journey:custom-kernels) explains how to add the '
            'libraries it needs.',
            'New to the platform? [Platform at a glance](journey:platform-at-a-glance) describes each '
            'part of it on one page.',
        ],
        'icon': 'fa-rocket',
        'audience': 'New users, AI developers and data scientists',
        # Estimate, not timed yet: time a full run through the steps and correct it.
        'duration': 'About 1 to 1.5 hours',
        'tools': 'Datasets, AI Models & Services, Projects, JupyterHub, MLflow, Trustworthiness Assessments',
        # The server's limits are also given in the notes of 'custom-kernels': keep both in step
        # with the JupyterHub configuration.
        'limitations': [
            'Resources: your server has 3 GB of memory, 1 vCPU core and no GPU. If a notebook goes over '
            '3 GB, the kernel is stopped and everything in memory is lost, so you have to run the notebook '
            'again from the top.',
            'Neural networks (TiDE here, or N-HiTS and similar models if you add them) need the most memory '
            'and time. Train them on small data and for a few NN_EPOCHS.',
            'This is a testing environment: please do not run long trainings here. One epoch of training '
            'over a file that is too big can take tens of minutes.',
            'Large files at their own resolution (1 second or 1 minute) are the most demanding: use '
            'SERIES_IDS to pick a few sensors, or set RESAMPLE = "1h".',
            'For larger datasets, such as the pilot ones, restart the kernel before running the notebook to '
            'save memory.',
        ],
        'steps': [
            {
                'title': 'Create a project',
                'body': [
                    'Everything you do in this tutorial (data, runs, models and assessments) is collected '
                    'in a project, so start with one.',
                    'In Projects, choose "Add new project", give it a name that starts with your name, for example "sam smart building '
                    'forecast", and choose the project type AI Model.',
                    'Your runs are logged in an experiment of this project, so create one for this tutorial. '
                    'On the confirmation page, choose "Open project", then choose "New experiment" in the '
                    'project\'s Experiments table and give the experiment a name with your name in it, for '
                    'example "sam-smart-forecast".',
                    '**Create experiments here, from the dashboard.** They cannot be created from the MLflow '
                    'interface or from code in JupyterHub.',
                ],
                'link': {'label': 'Add new project', 'url_name': 'project_creation'},
                'result': 'Your project opens, and its Experiments table lists your experiment next to the '
                          'default one created with the project, named "<project name>-default".',
            },
            {
                'title': 'Open the tutorial dataset and load it into your project',
                'body': [
                    'A forecast is only as good as the data behind it, so look at the data before you '
                    'model it.',
                    'In Assets, open Datasets and choose "SMART Building Energy Demand (Tutorial)" in the '
                    '"Public datasets" tab. It is a small CSV file with hourly readings from five homes.',
                    'Choose "Preview Data" to see the first rows, then read the Metadata Table. It describes '
                    'each time series present in the CSV along with its units.',
                    'Then choose "Load in Project", select your project and press Load. JupyterHub then '
                    'opens in a new tab. A sign-in page might appear instead of your workspace: click the '
                    'sign-in button to continue.',
                    'With your own model, you can load this dataset as well, or load your own or another '
                    'public dataset instead.',
                ],
                'link': {'label': 'Browse datasets', 'url_name': 'datasets_list'},
                'result': 'Your workspace opens in JupyterHub, with the data in your read-only "datasets" '
                          'folder. The dataset is listed under "Datasets used" on your project page.',
            },
            {
                'title': 'Run a notebook that logs your models',
                'body': [
                    'To know how good a model is, you need other models to compare it with, so the example '
                    'notebook trains three and logs each one.',
                    # "Load notebook" provisions it with force_notebook_refresh false: a copy the user
                    # already has is kept (core/views/ai_models.py, load_ai_model_notebook).
                    'In Assets, open [AI Models & Services](ai_models), open the "Smart Building Forecasting" card and choose '
                    '"Load notebook". The example notebook of the tutorial dataset, '
                    'smart_building_forecasting.ipynb, is copied into your "notebooks" folder and '
                    'JupyterHub opens on it. A sign-in page might appear first: click the sign-in button to '
                    'continue. If you already have a notebook with that name '
                    'there, your copy is kept as it is: to get a fresh copy, rename yours first and choose '
                    '"Load notebook" again. Keep the file name: section 8 of the notebook finds the '
                    'notebook by its file name.',
                    'Keep the EnergyGuard kernel. In the Settings cell of the notebook (section 1), set the '
                    'name of the experiment you created in step 1, exactly as the Experiments table of your '
                    'project shows it. Then choose "Run All Cells" in the Run menu. The notebook needs no '
                    'GPU and nothing to install, and it finishes in a few minutes.',
                    # TEST_SPLIT = 0.1 and the runs naive_seasonal, darts_linear_regression and
                    # darts_tide_mlp in the notebook. The neural network is there because FGSM and
                    # PGD need gradients.
                    'It keeps the last 10% of the data for testing and trains three models on the '
                    'rest: a naive baseline that repeats the same hour of the previous day (24 steps '
                    'earlier), a linear regression and a small neural network. Each model is logged as a '
                    'run in your experiment, with its parameters, its metrics and the model itself.',
                    'With your own model, drag your notebook into the "notebooks" folder of the JupyterHub '
                    'file browser. In it, select the experiment you created in step 1 with '
                    'mlflow.set_experiment, and log each model you train as a separate run, with its '
                    'metrics and the model itself (mlflow.<flavor>.log_model). No login or token is needed.',
                    '[Your first experiment](journey:first-experiment) shows the MLflow commands.',
                    '**The "datasets" folder is read-only**. Its files cannot be edited, deleted or saved over '
                    'from JupyterHub. If you need a modified copy of the data, save it in the "notebooks" '
                    'folder or another folder of your workspace.',
                    'JupyterHub admits a limited number of users at the same time. If you cannot get in, try again later.',
                    'When the notebook finishes, open your project: the Performance Metrics section shows a '
                    'card for each metric your runs logged, with a chart of its value in every run, and '
                    'lists the runs as R1, R2, R3 and so on. It is an overview that confirms your runs '
                    'reached your project; you compare them in the next step.',
                ],
                'code':'EXPERIMENT_NAME = "<your experiment name>"',
                # The notebook prints and logs MAE, RMSE and MASE (METRICS in its section 4).
                'result': 'One run is logged per model: three with the example notebook, which also prints '
                          'the error (RMSE and MAE) of each model on the test data.',
            },
            {
                'title': 'Compare the runs',
                'body': [
                    'Now find out which model forecasts best.',
                    'In Projects, open your project and click the experiment\'s name in the Experiments '
                    'table. The first time, MLflow asks you to log in again: choose "Login with Keycloak". '
                    # The link ends in #/experiments/<id>, which the Keycloak login cannot return to
                    # (the part after # never reaches the server), so the first time MLflow lands on
                    # its home page.
                    'If MLflow then opens on its home page, go back to your project and click the '
                    'experiment\'s name again. MLflow opens on the experiment, where you can tick the runs '
                    'and choose "Compare" '
                    'to see the parameters and metrics of each run side by side. For error metrics such as '
                    'RMSE and MAE, the best run has the lowest value.',
                ],
                'link': {'label': 'My projects', 'url_name': 'projects_list'},
                'result': 'You can tell which model has the lowest error and, with the example notebook, '
                          'whether it beats the naive baseline.',
            },
            {
                'title': 'Try your own variation',
                'body': [
                    'A first model is rarely the best one, so see whether a change improves it.',
                    'In the Settings cell of the notebook (section 1), change a setting of a model or the '
                    'features it uses, for example LAGS, NN_INPUT_LENGTH or NN_EPOCHS, as section 5 '
                    '"Try it yourself" suggests. Then click the Settings cell and choose "Run Selected Cell '
                    'and All Below" in the Run menu: the notebook runs again from the Settings down, with '
                    'your change. Section 6 then writes config.yaml again, for the neural network of the '
                    'new runs.',
                    'With your own model, change a setting of your model and run your notebook again in '
                    'the same experiment.',
                ],
                'result': 'New runs appear in the experiment, one per model: with the example notebook, '
                          'they have the same names as the earlier ones. Compare them with the earlier runs '
                          'to see whether your change helped.',
            },
            {
                'title': 'Register your best model',
                'body': [
                    'The model you trust should have a stable name and version, so that it can be tested, '
                    'shared and improved later.',
                    'In the experiment, open the "Models" tab, click your best model and choose "Register '
                    'model", then "Create new model". Each improved model you register later under the same '
                    'name becomes a new version. [Register your model in MLflow](journey:register-model) '
                    'shows each step with screenshots.',
                    # Only darts_tide_mlp is logged with mlflow.pytorch, which the robustness test
                    # needs; the other two are pyfunc models. REGISTERED_MODEL is set in section 5b.
                    'With the example notebook, only the neural network (darts_tide_mlp) can be tested in '
                    'step 7. To test your registered model there, register that one: section 5b of the '
                    'notebook shows how to point the test to it.',
                ],
                'result': 'Version 1 of your model appears in MLflow, linked to the run it came from.',
            },
            {
                'title': 'Test the robustness of your model',
                'body': [
                    'A forecast you can trust should not change much when its input changes a little, and '
                    'this test measures how much it does.',
                    'The cell of section 6 of the notebook, "Prepare the robustness test", writes '
                    'config.yaml next to the notebook. It is a configuration that points to the neural '
                    'network\'s run in MLflow, or to the model you registered (section 5b). Section 7 '
                    'explains how to change the attacks in it. Download it from the file browser of '
                    'JupyterHub.',
                    'In Trustworthiness Assessments, choose "Start Assessment" on the "Adversarial '
                    'Robustness" card, select your project and upload config.yaml.',
                    # Kept general on purpose: which models the robustness service accepts is not
                    # confirmed yet. Add the requirements once the colleague who owns it confirms them.
                    'With your own model, write a config.yaml of your own, starting from "Download example '
                    'config.yaml" on the same page or from the one the example notebook writes. The '
                    'configuration points to your model and to a test set in MLflow, and names the feature '
                    'and target columns of the test set, the task type and the range of the input values. '
                    'The [Robustness Assessment Tool](journey:robustness-guide) guide explains each field '
                    'of the configuration, which models are supported and how to read the report.',
                ],
                'link': {'label': 'Trustworthiness Assessments', 'url_name': 'trustworthiness:trustworthiness'},
                'result': 'When the test finishes, the Robustness Report opens after the processing page. It '
                          'summarises the first attack listed in the config, FGSM in the config.yaml of the '
                          'example notebook, and shows how much it degrades the forecasts of your model. '
                          '"Download Report" saves its metrics as JSON, and a CSV for each attack that ran '
                          'holds the attacked windows and both forecasts. The "Results" tab of '
                          'Trustworthiness Assessments lists your past assessments.',
            },
            {
                'title': 'Analyse the code of your model',
                'body': [
                    'The code around a model can carry security and quality problems of its own, so check '
                    'it as well.',
                    # Section 8 of the notebook writes code_analysis_upload.zip from NOTEBOOK_FILE,
                    # which is why the file must keep its name (step 3).
                    'Code Analysis scans a ZIP file with your code. This step adds about 5 minutes.',
                    'Save the notebook (Ctrl+S), then run the cell of section 8 of the notebook: it packs '
                    'the notebook into code_analysis_upload.zip, next to the notebook. In the file browser '
                    'of JupyterHub, right-click code_analysis_upload.zip and choose "Download".',
                    'In Trustworthiness Assessments, choose "Start Assessment" on the "Code Analysis" '
                    'card and select your project. Choose "Upload ZIP File", select '
                    'code_analysis_upload.zip, give the analysis a name and press "Upload and Continue".',
                    'With your own model, put your code in a .zip or .tar.gz file of up to 500 MB, or '
                    'choose "GitHub Repository" and enter the URL of its repository.',
                ],
                'link': {'label': 'Trustworthiness Assessments', 'url_name': 'trustworthiness:trustworthiness'},
                'result': 'A processing page follows, usually for under a minute, then the Analysis Report '
                          'with its Overview and Details tabs. Section 8 of the notebook, "Look at the code '
                          'analysis results", explains how to read it. The "Results" tab of Trustworthiness '
                          'Assessments lists the analysis with your other assessments.',
            },
            {
                'title': 'Complete the AI Act Questionnaire',
                'optional': True,
                'body': [
                    'In Trustworthiness Assessments, choose "Start Assessment" on the "AI Act '
                    'Questionnaire" card, select your project and answer the questions about your AI '
                    'system and your role. [Assess a project for trustworthiness](journey:assess-project) '
                    'describes every assessment of that page.',
                    'This step adds about 10 to 15 minutes.',
                    'Your answers are kept in your browser session: finish the questionnaire before you '
                    'log out.',
                ],
                'link': {'label': 'Trustworthiness Assessments', 'url_name': 'trustworthiness:trustworthiness'},
                'result': 'You see your role, the risk category of your AI system and the obligations that '
                          'apply. The assessment is saved on your project.',
            },
            {
                'title': 'Review your project',
                'body': [
                    'Look back at all your work in one place, as a reviewer would before trusting your '
                    'model.',
                    'Open your project: Performance Metrics shows every run of your experiment (click a run '
                    'to highlight it on every chart). Then open the "Results" tab of Trustworthiness '
                    'Assessments: it lists your assessments, each with a one-line summary of its findings.',
                ],
                'link': {'label': 'My projects', 'url_name': 'projects_list'},
                'result': 'One overview of your runs and of every assessment of your model.',
            },
            {
                'title': 'Try it on other data',
                'optional': True,
                'body': [
                    # The column names are fixed in the notebook's load_long (step 2), not settings:
                    # keep this text in step with it.
                    'Open another dataset, for example one of the pilot datasets, or '
                    '[contribute your own](journey:contribute-dataset), and load it into the same project. '
                    'Keep your own dataset under 500 MB, and mind the limitations at the top of this page.',
                    'In the file browser of JupyterHub, open the "datasets" folder. Each dataset loaded into '
                    'your project has a folder there, named after the dataset, and the files inside it keep '
                    'the names the data provider gave them, which can differ from the name of the dataset. '
                    'To get the path of a file, right-click it and choose "Copy Path".',
                    # As section 1 of the notebook explains it: keep both in step.
                    'With the example notebook, in its Settings cell (section 1), set DATA_FILE to that path '
                    'with "../" in front of it, because the notebook sits in the "notebooks" folder, and set '
                    'UNIT to the unit of the values. Leave SERIES_IDS at None to use every series in the '
                    'file, or list a few of them to save memory. Then run the notebook again.',
                    'The notebook reads files with one reading per row, in the columns datetime, values and '
                    'sensor_id (or timeseries_id), as in the tutorial and pilot datasets, and the time step '
                    'of the data must divide one day. Its settings have no column names to change. If the '
                    'new data has other columns, other units or another format, convert it first, as '
                    '[Improve your model with public data](journey:improve-with-public-data) describes.',
                ],
                'code': 'DATA_FILE = "../datasets/<dataset name>/<file name>.csv"',
                'link': {'label': 'Browse datasets', 'url_name': 'datasets_list'},
                'result': 'The same notebook runs on the new data, and its runs sit next to the earlier '
                          'ones in your experiment.',
            },
        ],
        'notes': [
            'If you wish to install new libraries, read '
            '[Your own Python environments and kernels](journey:custom-kernels) to create your own Python '
            'environment and use it as a kernel.',
            'In the feedback questionnaire, select N/A for any check you did not run.',
        ],
    },
    # The BER start-up journey follows the example notebook ber_startup_J2.ipynb. Its section
    # numbers, run names (experiment_result) and file names (experiment.json, config.yaml,
    # code_analysis_upload.zip) are the notebook's: keep this text in step with each new version.
    # Steps 7 and 8 follow the BER request flow of digitaltwins/ber: the requester is notified
    # (email and bell) when BER marks the request completed or rejected (tasks.py,
    # notify_ber_request_decision), and "Save and Open in JupyterHub" copies the result file to
    # datasets/ber-hydrogen-request-<id>/ (exports.py).
    {
        'slug': 'ber-startup',
        'group': 'journeys',
        'title': 'Test a model on a real electrolyzer start-up',
        'summary': 'Score models on the measured history of BER\'s PEM electrolyzer, then have BER run a real '
                   'start-up of your choice and see which model holds up on data it has never seen. Finish '
                   'by checking the model you trust for robustness, code quality and AI Act obligations.',
        'scenario': (
            'Sam is new to EnergyGuard and wants to see how a model is tested against a real asset, not only '
            'on past data. Sam can bring their own model or, without one, start from the example '
            'notebook that comes with this journey.'
        ),
        'intro': [
            '**The asset.** BER\'s PEM Electrolyzer Testing Facility in Genova runs a 14 kW MOSE PEM '
            'electrolyzer and offers two things. The dataset "Hydrogen Testing Platform: PEM '
            'Electrolyser Operations & Faults" in Datasets holds its measured history. Through '
            '[Experiment Request](ber-hydrogen-dt) you can also have BER run an experiment on the real '
            'electrolyzer: you set the control mode (current or power), the dryer regeneration mode and a '
            'setpoint schedule of up to 8 hours, and you get back the system state (dryer columns, stack '
            'voltage and current), the hydrogen production and the power consumption. A model that predicts '
            'any of these from the operating conditions can be scored on the history and then checked on a '
            'run designed to test it. If you have such a model, bring it and follow the same steps with it.',
            '**The example.** A PEM electrolyzer does not reach full power as soon as it starts: the '
            'controller holds the current back until the feed water warms up. Knowing how long that takes, '
            'and how much energy it uses, matters to anyone scheduling the electrolyzer. You will predict it '
            'from three conditions at the start (water temperature, process box temperature, current '
            'setpoint), compare models on BER\'s past start-ups, and then ask BER to run a real start-up you '
            'choose, to see which model you can trust on data it has never seen. Finally you check the model '
            'you trust for robustness, code quality and AI Act obligations.',
            'Each step says what to do on the platform and why, and names the notebook section that goes '
            'with it. Everything about settings and code, with examples, is in that notebook section. The '
            'notebook stops when it needs something from the platform and names the step to do.',
            'New to the platform? [Platform at a glance](journey:platform-at-a-glance) describes each '
            'part of it on one page.',
            # Access to BER's dataset follows the Terms of Service (settings.TERMS_GATED_PILOTS);
            # step 2 says what to do if it is not listed.
            # 'The BER dataset is available in the Datasets section.',
        ],
        'icon': 'fa-industry',
        'audience': 'AI developers testing a model against measured data from a real asset',
        'duration': 'About 1.5 hours, in two sessions a few days apart (BER runs your experiment in between)',
        'tools': 'Projects, Datasets, AI Models & Services, DTs & Facilities, JupyterHub, MLflow, '
                 'Trustworthiness Assessments',
        'steps': [
            {
                'part': {'label': 'Part A', 'title': 'Benchmark on BER data', 'duration': 'about 50 minutes'},
                'title': 'Create a project and an experiment',
                'body': [
                    'Everything you do in this journey (data, model runs, assessments) is collected in one '
                    'project, and the notebook logs its runs to an experiment in it.',
                    'In Projects, choose "Add new project", choose the project type AI Model and add a '
                    'one-line description, for example "BER start-up: general model vs BER baseline". On the '
                    'confirmation page, choose "Open project", then choose "New experiment" in the '
                    'project\'s Experiments table. Give the experiment a name that includes your own, because '
                    'names are shared across the platform, for example "sam-ber-startup".',
                    '**Create experiments here, from the dashboard.** They cannot be created from the MLflow '
                    'interface or from code in JupyterHub.',
                ],
                'link': {'label': 'Add new project', 'url_name': 'project_creation'},
                'notebook': 'section 1, Settings.',
                'result': 'Your project page, with the experiment in its Experiments table.',
            },
            {
                'title': 'Look at the data and load it',
                'body': [
                    'Before modelling the start-ups, see what BER actually measures.',
                    # The name of BER's pilot dataset on the production VM (renamed there, so not the
                    # "BER Pilot Data" of seed_pilot_datasets). Keep in step with core/views/ai_models.py.
                    'In Assets, open Datasets and choose "Hydrogen Testing Platform: PEM Electrolyser '
                    'Operations & Faults". Check the preview and metadata (tags, units, period). Then '
                    'choose "Load in Project", select your project and press Load, so that the file is '
                    'available in your notebook. JupyterHub opens in a new tab, with the data in your '
                    'read-only "datasets" folder.',
                    # Listed only for users who accepted the current Terms (settings.TERMS_EFFECTIVE_DATE);
                    # accounts made earlier accept them on the Datasets page (accounts.views.accept_terms).
                    'If it is not listed, accept the updated Terms and Conditions of Use / NDA at the top '
                    'of the Datasets page.',
                ],
                'link': {'label': 'Browse datasets', 'url_name': 'datasets_list'},
                'notebook': 'section 1, Settings.',
                'result': 'The dataset is listed under "Datasets used" on your project page.',
            },
            {
                'title': 'Run part A of the notebook',
                'body': [
                    'To know how good a model is before the real test, score it on BER\'s own history first.',
                    # The "BER Start-up" card of AI Models (core/views/ai_models.py) loads
                    # ber_startup_J2.ipynb from the "notebooks" bucket. Pending: upload it there.
                    'In Assets, open [AI Models & Services](ai_models), open the "BER Start-up" card and '
                    'choose "Load notebook". The notebook, ber_startup_J2.ipynb, is copied into your '
                    '"notebooks" folder and JupyterHub opens on it. If you took part in an earlier round of '
                    'testing, rename your old ber_startup_J2.ipynb first: "Load notebook" keeps a copy you '
                    'already have, so it would not bring you the new version.',
                    'Run the notebook from the top. It builds a table of BER\'s past start-ups and scores four '
                    'models on the most recent ones: the mean (reference), BER\'s own model, a general model '
                    'pre-trained on simulated electrolyzers, and the same general model fine-tuned on BER '
                    'data. You can add your own model. The notebook stops at section 6.',
                    'A glance at Performance Metrics on your project page confirms that the runs reached your '
                    'project.',
                ],
                'link': {'label': 'AI Models & Services', 'url_name': 'ai_models'},
                'notebook': 'sections 1 to 5 (your own model: 4c).',
                'result': 'The start-ups table and each model\'s errors, all logged to MLflow.',
            },
            {
                'title': 'Compare the models in MLflow',
                'body': [
                    'Your choice of model should rest on a record you can come back to in part B.',
                    'On the project page, choose "Open in MLflow". The first time, MLflow asks you to log in '
                    'again: choose "Login with Keycloak", then click your experiment\'s name again. Tick the '
                    'runs of your experiment and choose "Compare": the errors side by side, with each '
                    'model\'s parameters.',
                ],
                'result': 'The models\' errors side by side.',
            },
            {
                'title': 'Register the model you trust',
                'body': [
                    'The trustworthiness checks in part B refer to one fixed version of the model you stand '
                    'behind.',
                    'In MLflow, open that model\'s run and add a one-line description. Then, under "Logged '
                    'models", click the model: all of them are called "model", and the model\'s page shows the '
                    'run it comes from as "Source run" under "About this logged model". Choose "Register '
                    'model", then "Create new model", '
                    'with a '
                    'name that includes your own. [Register your model in MLflow](journey:register-model) '
                    'shows each step with screenshots.',
                    'The robustness test in step 9 needs one of the general models (zero-shot or '
                    'fine-tuned).',
                ],
                'notebook': 'section 1, Settings.',
                'result': 'Your model in the MLflow model registry.',
            },
            {
                'title': 'Choose your start-up',
                'body': [
                    'The setpoint is the one start condition you control, and a real run teaches you most '
                    'where the models disagree or where BER\'s history has no data.',
                    'In Assets, open DTs & Facilities, then PEM Electrolyzer Testing Facility and Experiment '
                    'Request, and read what an experiment can contain and its limits. Then choose the '
                    'setpoint in the notebook. The notebook freezes the models before the run, so that the '
                    'comparison in part B is fair, and writes experiment.json.',
                ],
                'link': {'label': 'Experiment Request', 'url_name': 'ber-hydrogen-dt'},
                'notebook': 'section 6.',
                'result': 'Each model\'s prediction at your setpoint, and experiment.json next to the notebook.',
            },
            {
                'title': 'Request the experiment',
                'body': [
                    'Now BER runs your start-up on the real electrolyzer: the test that none of the models '
                    'has seen.',
                    'In the file browser of JupyterHub, right-click experiment.json and choose "Download". On '
                    'the same Experiment Request page, under "Experiment setup", choose the BER 14 kW unit as '
                    '"Electrolyzer unit" and either "Start condition": the notebook uses the starting '
                    'temperature measured in the run. Then upload the file and choose "Submit Experiment '
                    'Request". The '
                    'request opens with the status Pending, and "View requests" lists it with your other '
                    'requests. While it is pending, you can still cancel it.',
                    '**Expect a few days.** BER runs requests by hand, usually as the first start of a day. '
                    'When the run is done, BER attaches its measured data to your request and marks it '
                    'Completed, and you receive an email and a notification in the bell at the top of the '
                    'page. If BER cannot run it, the request is marked Rejected, with the reason.',
                ],
                'link': {'label': 'Experiment Request', 'url_name': 'ber-hydrogen-dt'},
                'result': 'Your request listed under "View requests", with the status Pending.',
            },
            {
                'part': {
                    'label': 'Part B', 'title': 'Compare with the measured start-up', 'duration': 'about 40 minutes',
                },
                'title': 'Compare your models with the measured start-up',
                'body': [
                    'This is where you find out which model you can trust on a start-up it has never seen.',
                    'When the notification arrives, open your request from it or from "View requests". Its '
                    'page shows the measured run in charts. Choose "Save and Open in JupyterHub": the result '
                    'file (.lp) is copied into your "datasets" folder, in a folder named '
                    'ber-hydrogen-request-<number>, and JupyterHub opens.',
                    'In the file browser of JupyterHub, right-click the .lp file, choose "Copy Path" and '
                    'paste it into RUN_FILE in section 1 of the notebook. Then run part B of the notebook. '
                    'It finds your start-up in the file by itself.',
                ],
                'link': {'label': 'View requests', 'url_name': 'ber-hydrogen-runs'},
                'notebook': 'section 7.',
                'result': 'The measured start-up and each model\'s error, logged to MLflow as experiment_result.',
            },
            {
                'title': 'Test your registered model for robustness',
                'body': [
                    'Sensor readings are noisy, so a model you trust should not change its prediction much '
                    'when the inputs move a little.',
                    'Run section 8 of the notebook and download config.yaml the same way as experiment.json. '
                    'Then, in Trustworthiness Assessments, choose "Start Assessment" on the "Adversarial '
                    'Robustness" card, select your project and upload config.yaml. The '
                    '[Robustness Assessment Tool](journey:robustness-guide) guide explains the configuration '
                    'and the report.',
                ],
                'link': {'label': 'Trustworthiness Assessments', 'url_name': 'trustworthiness:trustworthiness'},
                'notebook': 'section 8.',
                'result': 'A robustness report: the error on clean and on attacked inputs, per attack.',
            },
            {
                'title': 'Analyse the code',
                'body': [
                    'The code that produced your model is part of what you stand behind.',
                    'Run section 9 of the notebook and download code_analysis_upload.zip. Then, in '
                    'Trustworthiness Assessments, choose "Start Assessment" on the "Code Analysis" card and '
                    'select your project. Choose "Upload ZIP File", add a short note and press "Upload and '
                    'Continue".',
                ],
                'link': {'label': 'Trustworthiness Assessments', 'url_name': 'trustworthiness:trustworthiness'},
                'notebook': 'section 9.',
                'result': 'A code analysis report, with its findings by severity and mapped to CWE.',
            },
            {
                'title': 'Review and assess compliance',
                'body': [
                    'Put the evidence on your model in one place and see what the AI Act asks of it.',
                    'Start with Performance Metrics on your project page, the overview of everything your '
                    'project has logged. Then open the "Results" tab of Trustworthiness Assessments and your '
                    'two reports. Finally, choose "Start Assessment" on the "AI Act Questionnaire" card and '
                    'answer it for your model.',
                    'Your answers are kept in your browser session: finish the questionnaire before you log '
                    'out.',
                ],
                'link': {'label': 'Trustworthiness Assessments', 'url_name': 'trustworthiness:trustworthiness'},
                'result': 'Your assessments listed together, and your model\'s AI Act role, risk category and '
                          'the obligations that apply.',
            },
        ],
        'extras': [
            {
                'title': 'Request another start-up',
                'body': [
                    'Request a start-up at a different setpoint, preferably a cold morning start at a high '
                    'setpoint, from section 6 of the notebook.',
                ],
            },
            {
                'title': 'Test other models and data',
                'body': [
                    'Browse [AI Models & Services](ai_models) and [Datasets](datasets_list) for other models '
                    'and datasets you could test the same way.',
                ],
            },
        ],
    },
    # The RDN frequency journey follows the example notebook rdn_frequency_J2.ipynb. Its text is
    # the colleague's, kept as written: the steps say what to do on the platform and why, and the
    # settings and code are left to the notebook section each step names. Only names that differ
    # from the platform are changed (the card's name, "Create new model", "risk category"), and
    # step 5 says why a general model is the one to register. Keep it in step with each new
    # version of the notebook: section numbers, run names (test_result) and file names
    # (scenario_A.txt, scenario_test.txt, config.yaml, code_analysis_upload.zip).
    # Steps 3 and 7 follow the Grid Simulation flow of digitaltwins/rdn: a run waits under Runs,
    # and "Open in JupyterHub" on its page copies result.json to datasets/rdn-grid-run-<id>/
    # (exports.py).
    {
        'slug': 'rdn-frequency',
        'group': 'journeys',
        'title': 'Early warning of frequency excursions on a transmission grid twin',
        'summary': 'Develop detectors of frequency excursions on one section of RDN\'s digital twin of the '
                   'Portuguese transmission grid, then test them, frozen, on a section none of them has seen. '
                   'Finish by checking the detector you trust for robustness, code quality and AI Act '
                   'obligations.',
        'scenario': (
            'Alice is new to EnergyGuard and wants to see how a model behaves on a realistic grid, not only on '
            'a dataset. Alice can bring their own model or, without one, start from the example notebook '
            'that comes with this journey.'
        ),
        'intro': [
            '**The asset.** RDN\'s digital twin models the Portuguese high-voltage grid, split into grid '
            'sections. Its [Grid Simulation](rdn-grid-dt) service takes power setpoints for the units of a '
            'section and returns, for every setpoint, 10 seconds of grid frequency, voltages and currents. It '
            'runs three use cases automatically: frequency control, voltage control and checking market '
            'results against the grid. A model that predicts how the grid reacts to a change in power can be '
            'developed on one section and then tested on another. If you have such a model, you can add it to '
            'the comparison; the full path (register, test, robustness) runs on the general model.',
            '**The example.** When a power plant suddenly produces less (or more), grid frequency moves away '
            'from 50 Hz. If it moves too far, protection systems react, so operators want an early warning. '
            'You will test detectors that look at the first 1.5 seconds after a power change and predict '
            'whether frequency will leave its safe band in the seconds that follow. You compare a simple rule '
            'with a general model trained elsewhere, before and after adapting it to one grid section. Then '
            'you test them, frozen, on a section none of them has seen, and check the one you trust for '
            'robustness, code quality and AI Act obligations.',
            'Each step says what to do on the platform and why, and names the notebook section that goes '
            'with it. Everything about settings and code is in that notebook section. The notebook stops when '
            'it needs something from the platform and says what to do.',
            'When a step asks you to set a value in section 1, edit it, run section 1 again, then run only the '
            'sections the step names: select each cell and press Shift+Enter, or use Run > Run Selected Cell.',
            '**About the waits:** each twin run takes about 30 minutes, longer when RDN\'s simulator is busy. '
            'You don\'t need to keep the page open: the run waits for you under Runs on the Grid Simulation '
            'page.',
            'New to the platform? Read [Platform at a glance](journey:platform-at-a-glance) first.',
        ],
        'icon': 'fa-bolt',
        'audience': 'AI developers who want to test a model on a digital twin of a real power grid',
        'duration': 'About 1.5 h in one sitting, including two waits of about 30 min while the twin runs',
        'tools': 'Projects, Assets (DTs & Facilities, AI Models & Services), JupyterHub, MLflow, '
                 'Trustworthiness Assessments',
        'steps': [
            {
                'part': {
                    'label': 'Part A', 'title': 'Develop on grid section A',
                    'duration': 'about 50 min, including a 30 min wait',
                },
                'title': 'Create a project and an experiment',
                'body': [
                    'Everything you do in this journey is collected in one project, and the notebook logs its '
                    'results to an experiment in it.',
                    'In Projects, create a project of type AI Model with a one-line description, e.g. "Grid '
                    'frequency early warning". On the project page, click New experiment and give it a name '
                    'that includes your own (names are shared across the platform), e.g. alice-rdn-frequency.',
                    'Creating the project also creates an experiment named "<project name>-default": ignore it '
                    'and use the one you create with New experiment.',
                    'Create experiments here, from the dashboard: they cannot be created from MLflow or from '
                    'code in JupyterHub.',
                ],
                'link': {'label': 'Add new project', 'url_name': 'project_creation'},
                'notebook': 'section 1.',
                'result': 'Your project page with the experiment in its Experiments table.',
            },
            {
                'title': 'Open the notebook and prepare your first run',
                'body': [
                    'The twin needs a list of power changes to simulate. The notebook writes one for you, '
                    'from small changes to large ones.',
                    # The "RDN Grid Frequency" card of AI Models (core/views/ai_models.py) loads
                    # rdn_frequency_J2.ipynb from the "notebooks" bucket.
                    'In Assets > AI Models & Services, open the RDN Grid Frequency card and click Load '
                    'notebook: JupyterHub opens on rdn_frequency_J2.ipynb (a sign-in page might appear first: '
                    'click the sign-in button). If JupyterHub then shows "Server not running", click Launch '
                    'Server: the notebook opens after the server starts. If you took part in an earlier round of '
                    'testing, rename your old rdn_frequency_J2.ipynb first, so that Load notebook copies the new '
                    'one.',
                    'Keep the EnergyGuard kernel and run the notebook from the top with Run > Run All Cells: it '
                    'needs no GPU and nothing to install. It stops after section 2 and tells you how to fill in '
                    'the request form. The stop is a red error in section 3 asking you to set a value in '
                    'section 1: this is expected, not a failure.',
                ],
                'link': {'label': 'AI Models & Services', 'url_name': 'ai_models'},
                'notebook': 'sections 1 and 2.',
                'result': 'scenario_A.txt next to the notebook.',
            },
            {
                'title': 'Request the section A run',
                'body': [
                    'This is the data your detectors learn from and are first scored on.',
                    'Open Assets > DTs & Facilities > Large-Scale Portuguese Transmission Network > Grid '
                    'Simulation. The form opens with other defaults: change every field to the values the '
                    'notebook prints, then click Run simulation. Expect about 30 minutes. Meanwhile, read '
                    'notebook sections 3 to 5 to see what comes next, and if you have your own detector, '
                    'prepare it in section 4c.',
                    'When the run is complete, open it under Runs and click Open in JupyterHub: the result is '
                    'copied to datasets/rdn-grid-run-<request id>/result.json in your workspace. This opens an '
                    'extra JupyterLab tab on the Launcher; you can close it and continue in the notebook tab.',
                ],
                'link': {'label': 'Grid Simulation', 'url_name': 'rdn-grid-dt'},
                'result': 'Your run\'s result.json in the JupyterHub file browser.',
            },
            {
                'title': 'Compare the detectors on section A',
                'body': [
                    'Before the real test, find out how each detector does on the grid it is adapted to.',
                    'Point the notebook to your run and run sections 3 to 5. It scores a simple rule, the '
                    'general model as it is, the same model adapted on part of section A, and yours if you '
                    'added one.',
                    'A glance at Performance Metrics on your project page confirms the runs reached your '
                    'project.',
                ],
                'notebook': 'sections 3 to 5 (your own detector: 4c).',
                'result': 'Each detector\'s correct calls, missed excursions and false alarms, logged to MLflow.',
            },
            {
                'title': 'Register the detector you trust',
                'body': [
                    'The checks in part B refer to one fixed version of the detector you stand behind.',
                    'On the project page, click Open in MLflow (the first time, choose "Login with Keycloak"). '
                    'If MLflow opens on its home page ("Welcome to MLflow"), click your experiment\'s name in '
                    'the Experiments list; a pop-up "We\'ve automatically detected the experiment type..." can '
                    'be closed. Select the runs of your experiment and click Compare. Open the run of the '
                    'detector you trust, add a one-line description, then under Logged models click the model '
                    '(all are called "model"; its page shows the run it came from as Source run under About '
                    'this logged model), Register model > Create new model, with a name that includes your '
                    'own.',
                    # Only the general detectors are logged with mlflow.pytorch (log_torch in section
                    # 4b); the RoCoF rule and the user's detector are runs without a model.
                    'Only the general models (zero-shot or fine-tuned) are logged with a model, so register one '
                    'of them: the robustness test needs it.',
                ],
                'notebook': 'section 1.',
                'result': 'Your detector in the MLflow model registry.',
            },
            {
                'title': 'Freeze the detectors and plan your test',
                'body': [
                    'A fair test means no detector can change after it has seen the test data.',
                    'Choose another grid section in the notebook and run section 6: it freezes the detectors '
                    'and writes the power changes for your test run. Do not run section 4 again before '
                    'section 6, because each run of section 4 logs new MLflow runs (once section 6 has frozen '
                    'the detectors, section 4 reuses their runs).',
                    'Section 6 also logs a run named test_request, with scenario_test.txt and '
                    'frozen_models.json, so expect one more run in Compare.',
                ],
                'notebook': 'section 6.',
                'result': 'scenario_test.txt next to the notebook.',
            },
            {
                'part': {
                    'label': 'Part B', 'title': 'Evaluate generalization and trustworthiness',
                    'duration': 'about 40 min, including a 30 min wait',
                },
                'title': 'Test the frozen detectors on another section',
                'body': [
                    'This is where you find out whether a detector adapted to one part of the grid still works '
                    'on another.',
                    'Request a second run on Grid Simulation the same way, with the section you chose and '
                    'scenario_test.txt. Expect about 30 minutes again. When it is complete, click Open in '
                    'JupyterHub on the run, point the notebook to it and run section 7.',
                ],
                'link': {'label': 'Grid Simulation runs', 'url_name': 'rdn-grid-runs'},
                'notebook': 'section 7.',
                'result': 'Each frozen detector\'s score on the new section, logged to MLflow as test_result.',
            },
            {
                'title': 'Test your registered detector for robustness',
                'body': [
                    'Measurements are noisy, so a detector you trust should not change its call when its '
                    'inputs move a little.',
                    'Run notebook section 8, then in the Jupyter file browser right-click config.yaml and '
                    'choose Download. In Trustworthiness Assessments > Adversarial Robustness, click Start '
                    'Assessment, select your project and click Start Assessment, then upload it on "Provide '
                    'Evaluation Config" and click Next. EVALUATION NAME can be left empty: the report title '
                    'comes from name: in config.yaml.',
                ],
                'link': {'label': 'Trustworthiness Assessments', 'url_name': 'trustworthiness:trustworthiness'},
                'notebook': 'section 8.',
                'result': 'A robustness report comparing errors on clean and disturbed inputs.',
            },
            {
                'title': 'Analyse the code',
                'body': [
                    'The code that produced your detector is part of what you stand behind.',
                    'Run notebook section 9 and download code_analysis_upload.zip the same way. In '
                    'Trustworthiness Assessments > Code Analysis, select your project and choose Upload ZIP '
                    'File. On "Configure Local ZIP Source", set ANALYSIS NAME to any name (e.g. one that '
                    'includes your own), leave ROOT FOLDER INSIDE ARCHIVE empty (the zip holds the notebook at '
                    'its top level), add a short note in NOTES, upload the zip and click Upload and Continue.',
                    'The page suggests placing the project files under a single top-level folder; this does '
                    'not apply to code_analysis_upload.zip.',
                ],
                'link': {'label': 'Trustworthiness Assessments', 'url_name': 'trustworthiness:trustworthiness'},
                'notebook': 'section 9.',
                'result': 'A code-analysis report with findings by severity.',
            },
            {
                'title': 'Review and assess compliance',
                'body': [
                    'Put the evidence on your detector in one place and see what the AI Act asks of it.',
                    'Start with Performance Metrics on your project page, the overview of everything your '
                    'project has logged. Then in Trustworthiness Assessments > Results, open your two reports, '
                    'and fill in the AI Act Questionnaire for your detector, answering for it as it would be '
                    'put into service.',
                ],
                'link': {'label': 'Trustworthiness Assessments', 'url_name': 'trustworthiness:trustworthiness'},
                'result': 'Your assessments listed together, and your detector\'s AI Act role, risk category and '
                          'open obligations.',
            },
        ],
        'extras': [
            {'title': 'Test on a third section (notebook section 6).'},
            {
                'title': 'Test other twins and models',
                'body': [
                    'Browse Assets > DTs & Facilities and AI Models & Services for other twins and models you '
                    'could test the same way.',
                ],
            },
        ],
    },
    {
        'slug': 'first-experiment',
        'group': 'howto',
        'title': 'Your first experiment',
        'summary': 'Create a project, open a dataset in JupyterHub and track your first run in MLflow.',
        'scenario': (
            'Alice develops a tool that estimates how much energy a building could save with '
            "different renovation actions. Alice wants to train the tool's model on a dataset and "
            'keep track of every training run.'
        ),
        'icon': 'fa-flask',
        'audience': 'AI developers and data scientists',
        'duration': 'About 20 minutes',
        'tools': 'Projects, Datasets, JupyterHub, MLflow',
        'steps': [
            {
                'title': 'Create a project',
                'body': [
                    'A project groups your data, notebooks and tracked runs. Give it a name and choose '
                    'the project type that fits your work, for example AI Model.',
                ],
                'link': {'label': 'Add new project', 'url_name': 'project_creation'},
                'result': 'The project opens with a default MLflow experiment already created for it. '
                          'You can see the experiment in the project\'s Experiments table.',
            },
            {
                'title': 'Open your workspace in JupyterHub',
                'body': [
                    'On your project page, choose "Open in Jupyter". JupyterHub is your personal workspace, '
                    'where you write and run your code.',
                    'The EnergyGuard kernel is selected by default and comes with the Python packages you '
                    'need, so there is nothing to install.',
                ],
                'link': {'label': 'My projects', 'url_name': 'projects_list'},
            },
            {
                'title': 'Bring in a dataset',
                'optional': True,
                'body': [
                    'To train on data, open a dataset ([contribute your own](journey:contribute-dataset), '
                    'or choose a public one), '
                    'choose "Load in Project", select your project and press Load.',
                    'The dataset is copied into the "datasets" folder of your workspace. **That folder is '
                    'read-only**: the original data can only be changed from the platform.',
                ],
                'link': {'label': 'Browse datasets', 'url_name': 'datasets_list'},
                'result': 'JupyterHub opens with the dataset in your "datasets" folder, and the dataset is '
                          'listed on your project page.',
            },
            {
                'title': 'Track your runs in MLflow',
                'body': [
                    'In your notebook, set your project\'s experiment and log the parameters and metrics of '
                    'your training with the usual MLflow commands. No login or token is needed: the workspace '
                    'is already connected to MLflow.',
                    'The experiment\'s name is shown in the Experiments table of your project. You can also '
                    'log artifacts, such as a table of metrics, and the trained model itself.',
                    'New experiments can only be created from the dashboard, with "New experiment" in the '
                    'Experiments table of your project. They cannot be created from the MLflow interface or '
                    'from JupyterHub, so mlflow.set_experiment must name an experiment that already exists.',
                ],
                'code': (
                    'import mlflow\n'
                    'mlflow.set_experiment("<your experiment name>")\n'
                    '\n'
                    'with mlflow.start_run(run_name="first_run"):\n'
                    '    mlflow.log_param("model", "baseline")\n'
                    '    mlflow.log_metric("rmse", 0.42)'
                ),
            },
            {
                'title': 'See your results',
                'body': [
                    'In Projects, open your project and click the experiment\'s name. MLflow opens on that '
                    'experiment, with every run listed so that you can compare their parameters, metrics '
                    'and artifacts.',
                ],
                'link': {'label': 'My projects', 'url_name': 'projects_list'},
            },
            {
                'title': 'Register your model',
                'optional': True,
                'body': [
                    'If you logged the model, register it in MLflow to keep it under a name of your choice. '
                    'In the experiment, open the "Models" tab, click the model and choose "Register model", '
                    'then "Create new model".',
                    'Each improved model you register later under the same name becomes a new version, so you '
                    'can compare the versions and always trace which one came from which run. The '
                    '[Register your model in MLflow](journey:register-model) journey walks through each '
                    'step with screenshots.',
                ],
                'result': 'Version 1 of your model appears in MLflow.',
            },
        ],
    },
    {
        'slug': 'improve-with-public-data',
        'group': 'howto',
        'title': 'Improve your model with public data',
        'summary': 'Train the same model on a richer public dataset from the platform, compare the runs and '
                   'keep the better model as a new version.',
        'scenario': (
            "Alice's first model was trained on a small dataset of their own. To get a more accurate "
            'model, Alice looks for more data on the platform.'
        ),
        'icon': 'fa-chart-line',
        'audience': 'AI developers and data scientists',
        'duration': 'About 20 minutes',
        'tools': 'Datasets, JupyterHub, MLflow',
        'steps': [
            {
                'title': 'Find a public dataset',
                'body': [
                    'In Datasets, open the "Public datasets" tab and filter by the energy domain of your '
                    'work.',
                    'Choose "Preview Data" on the dataset page to check that its columns match your own data.',
                    'If you have not trained a first model yet, start with '
                    '[Your first experiment](journey:first-experiment).',
                ],
                'link': {'label': 'Browse datasets', 'url_name': 'datasets_list'},
            },
            {
                'title': 'Add it to your project',
                'body': [
                    'On the dataset page, choose "Load in Project", select the same project as your first '
                    'model and press Load.',
                ],
                'result': 'JupyterHub opens with the new dataset in your "datasets" folder, next to your own.',
            },
            {
                'title': 'Bring the data into the same format',
                'body': [
                    'If the columns or units differ from your own data, preprocess the new dataset in your '
                    'notebook so that your model can read it. The dataset page lists each column with its '
                    'unit and description.',
                ],
            },
            {
                'title': 'Train again in the same experiment',
                'body': [
                    'In your notebook, change the file path to the new dataset and keep the same experiment, '
                    'so that the two runs sit side by side. Give the new run its own name and run the training.',
                ],
                'code': (
                    'import mlflow\n'
                    'mlflow.set_experiment("<your experiment name>")\n'
                    '\n'
                    'with mlflow.start_run(run_name="with_public_data"):\n'
                    '    ...  # train and evaluate as before\n'
                    '    mlflow.log_metric("rmse", 0.38)'
                ),
            },
            {
                'title': 'Register the new version and compare',
                'body': [
                    'If you did not register your first model, register it now. Then register the model of '
                    'the new run under the same name, so that it becomes version 2, and compare the two '
                    'versions in MLflow. '
                    '[Register your model in MLflow](journey:register-model) shows each step.',
                ],
                'result': 'You see the metrics of both versions side by side and whether the richer data '
                          'improved your model.',
            },
        ],
    },
    {
        'slug': 'register-model',
        'group': 'howto',
        'title': 'Register your model in MLflow',
        'summary': 'Register a model logged in MLflow, keep each improved model as a new version and compare '
                   'the versions.',
        'scenario': (
            'Alice has logged the models of several training runs in MLflow and wants to keep the best '
            'ones under one name, with a version for each improvement.'
        ),
        'icon': 'fa-code-branch',
        'audience': 'AI developers and data scientists',
        'duration': 'About 5 minutes',
        'tools': 'Projects, MLflow',
        'steps': [
            {
                'title': 'Open the model in MLflow',
                'body': [
                    'You need a model logged in MLflow from a training run, as in '
                    '[Your first experiment](journey:first-experiment).',
                    'In Projects, open your project and click the experiment\'s name. MLflow opens on the '
                    'experiment.',
                    'Choose "Models" in the experiment\'s menu on the left. The table lists every model logged '
                    'in the experiment, with the run it came from and its metrics and parameters. The '
                    '"Registered models" column shows which of them are already registered.',
                ],
                'link': {'label': 'My projects', 'url_name': 'projects_list'},
                'images': [
                    {
                        'src': 'assets/img/journeys/mlflow-experiment-models.png',
                        'alt': 'The Models tab of an MLflow experiment, listing three logged models with their '
                               'source run, registered models, metrics and parameters.',
                        'caption': 'The models logged in the experiment.',
                    },
                ],
            },
            {
                'title': 'Register it',
                'body': [
                    'Click the name of the model you want to keep. Its page shows the metrics, parameters '
                    'and run of the model. Choose "Register model" at the top right.',
                    'The first time, select "Create new model" in the window that opens, give the model a '
                    'name and press "Register". For each improved model after that, select the name you '
                    'already have instead of creating a new one, so that it is kept as a new version.',
                ],
                'images': [
                    {
                        'src': 'assets/img/journeys/mlflow-logged-model.png',
                        'alt': 'The page of a logged model in MLflow, marked "Not registered", with the '
                               '"Register model" button at the top right.',
                        'caption': 'A logged model that is not registered yet.',
                    },
                    {
                        'src': 'assets/img/journeys/mlflow-register-dialog.png',
                        'alt': 'The "Register model" window with an existing registered model selected.',
                        'caption': 'Registering the model under an existing name, as a new version.',
                    },
                ],
                'result': 'The model is registered as version 1 of a new name, or as the next version of an '
                          'existing one, linked to the run it came from.',
            },
            {
                'title': 'Find your registered model',
                'body': [
                    'Go to the MLflow home page, outside the experiment, by clicking the EnergyGuard logo at '
                    'the top left, and choose "Models" in the menu on the left.',
                    'This page lists every registered model with its latest version. Click the name of your '
                    'model.',
                ],
                'images': [
                    {
                        'src': 'assets/img/journeys/mlflow-registered-models.png',
                        'alt': 'The Registered Models page of MLflow, listing two models with their latest '
                               'version and last modified date.',
                        'caption': 'The registered models in MLflow.',
                    },
                ],
            },
            {
                'title': 'Compare the versions',
                'optional': True,
                'body': [
                    'The model page lists its versions with the date each was registered. Once there are two '
                    'or more, tick the versions you want to compare and press "Compare".',
                ],
                'images': [
                    {
                        'src': 'assets/img/journeys/mlflow-model-versions.png',
                        'alt': 'The page of a registered model in MLflow, with versions 1 and 2 ticked and the '
                               '"Compare" button next to the Versions heading.',
                        'caption': 'Selecting two versions to compare.',
                    },
                ],
                'result': 'You see the parameters and metrics of the versions side by side.',
            },
        ],
    },
    {
        'slug': 'contribute-dataset',
        'group': 'howto',
        'title': 'Contribute a dataset',
        'summary': 'Upload a dataset, describe it and publish it so that others on the platform can use it.',
        'scenario': (
            'Marta works at a pilot site that collects energy measurements and wants other '
            'researchers on the platform to be able to use the data.'
        ),
        'icon': 'fa-database',
        'audience': 'Data publishers, such as research groups and energy companies',
        'duration': 'About 10 minutes, plus the review',
        'tools': 'Datasets',
        'steps': [
            {
                'title': 'Start the upload',
                'body': [
                    'In Datasets, choose "Add new dataset". The upload has three parts: General, Upload and '
                    'Metadata.',
                ],
                'link': {'label': 'Add new dataset', 'url_name': 'dataset_upload'},
            },
            {
                'title': 'Describe the dataset',
                'body': [
                    'Give it a name, a description and the label of its energy domain',
                    'Tick "Do you want this dataset to be publicly available?" to submit it for publication. '
                    'Leave it unticked to keep the dataset private to you.',
                ],
            },
            {
                'title': 'Upload the file',
                'body': [
                    'Upload a .csv file, or a .zip archive with several files, of up to 500 MB. Keep the tab '
                    'open until the upload finishes.',
                ],
                'result': 'You receive an email when the upload is complete.',
            },
            {
                'title': 'Add metadata',
                'body': [
                    'Describe each column of your data with its unit and a short description, so that others '
                    'can understand it. Metadata is required, and you can provide it in one of two ways:',
                    'Upload a .json file in the format below, or insert it manually: choose "+ Add row" and '
                    'fill in the feature name, unit and description of each column. Use one of the two, not both.',
                ],
                'code': (
                    '{\n'
                    '  "temperature": ["°C", "Ambient temperature"],\n'
                    '  "humidity": ["%", "Relative humidity"]\n'
                    '}'
                ),
            },
            {
                'title': 'Wait for the review',
                'body': [
                    'A public dataset is checked by a reviewer before it appears in the public catalogue. Until '
                    'then its page shows "Awaiting review".',
                    'If it is rejected, its page shows the reason. A rejected dataset stays out of the public '
                    'catalogue, and editing it does not send it for review again: upload a corrected version '
                    'as a new dataset.',
                ],
                'result': 'You are notified of the decision. Once approved, the dataset is listed in Public '
                          'datasets for everyone.',
                'link': {'label': 'Datasets', 'url_name': 'datasets_list'},
            },
        ],
    },
    {
        'slug': 'pilot-twin-scenario',
        'group': 'howto',
        'title': 'Run a scenario on a pilot digital twin',
        'summary': 'Pick one of the pilot digital twins, run a scenario on it and take the result into a notebook.',
        'scenario': (
            'Rui works for a grid operator and wants to see how the network behaves in a new scenario '
            'before trying it on the real system.'
        ),
        'icon': 'fa-diagram-project',
        'audience': 'Engineers, analysts, researchers and decision-makers',
        'duration': 'About 15 minutes',
        'tools': 'Digital Twins, JupyterHub',
        'steps': [
            {
                'title': 'Pick a digital twin',
                'body': [
                    'DTs & Facilities lists the pilot sites of EnergyGuard. You can run scenarios on the '
                    'Transmission Grid (RDN), the CIEMAT Microgrid and the Antrodoco energy community, and '
                    'request experiments at the PEM Electrolyzer facility (BER).',
                ],
                'link': {'label': 'DTs & Facilities', 'url_name': 'digitaltwins-list'},
            },
            {
                'title': 'Choose a service',
                'body': [
                    'On the twin\'s page, "What can you do here?" lists the services you can use, for example '
                    'Grid Simulation, Renewable Generation Forecasting or PV Production Forecast, and the '
                    'twin\'s pilot data under "Datasets".',
                ],
            },
            {
                'title': 'Configure the scenario',
                'body': [
                    'Fill in the inputs the service asks for: a plant or a location, the time range, the assets '
                    'or the use case to simulate. Each service page explains what it needs.',
                ],
            },
            {
                'title': 'Run it',
                'body': [
                    'Choose "Run simulation" or "Run forecast". Most services answer within seconds. A grid '
                    'simulation on the RDN twin can take longer: you can leave the page and come back to it.',
                    'At the PEM Electrolyzer facility, choose "Submit Experiment Request" instead. The BER '
                    'laboratory runs the experiment and you are notified when the result is ready.',
                ],
                'result': 'The results appear on the page as charts and figures.',
            },
            {
                'title': 'Find your earlier runs',
                'body': [
                    'Every service keeps your runs: open "My runs", "View runs" or, at BER, "View requests" '
                    'on the service page to reopen a result or delete one you no longer need.',
                ],
            },
            {
                'title': 'Analyse the result in JupyterHub',
                'body': [
                    'On a result, choose "Save and Open in JupyterHub" (or "Open in JupyterHub") to copy it '
                    'into your JupyterHub folder.',
                ],
                'result': 'JupyterHub opens in a new tab with the result in your folder.',
            },
        ],
    },
    {
        'slug': 'assess-project',
        'group': 'howto',
        'title': 'Assess a project for trustworthiness',
        'summary': 'Run the EU AI Act questionnaire, a code analysis and a robustness test on one of your projects.',
        'scenario': (
            'Kate is responsible for compliance in a team that builds an AI service for grid '
            'operators. Before release, Kate needs to check the service against the EU AI Act and '
            'test its code and model.'
        ),
        'icon': 'fa-shield-halved',
        'audience': 'Providers and deployers of AI systems',
        'duration': 'About 45 minutes',
        'tools': 'AI Act questionnaire, Code analysis, Adversarial robustness',
        'steps': [
            {
                'title': 'Open Trustworthiness Assessments',
                'body': [
                    'Each assessment is attached to a project. You can assess the projects you and '
                    'your team created.',
                ],
                'link': {'label': 'Trustworthiness Assessments', 'url_name': 'trustworthiness:trustworthiness'},
            },
            {
                'title': 'Complete the EU AI Act questionnaire',
                'body': [
                    'On the "AI Act Questionnaire" card choose "Start Assessment", select your project and '
                    'start. Answer the questions about your AI system and your role.',
                    'Your answers are kept in your browser session: finish the questionnaire before you log out.',
                ],
                'result': 'You see your role, the risk category of your AI system and the obligations that '
                          'apply. The assessment is saved on your project.',
            },
            {
                'title': 'Analyse your code',
                'body': [
                    'On the "Code Analysis" card choose "Start Assessment" and select your project. Then '
                    'choose "GitHub Repository" and enter the repository URL or choose "Upload ZIP File".',
                ],
                'result': 'The scan runs in the background and its findings appear when it finishes.',
            },
            {
                'title': 'Test robustness against adversarial attacks',
                'body': [
                    'On the "Adversarial Robustness" card choose "Start Assessment" and select your project. '
                    'Upload a YAML configuration that points to your model in MLflow and lists the attacks '
                    'to run. Use "Download example config.yaml" on that page as a starting point.',
                    'This test needs a model logged in MLflow, so it applies to AI model projects.',
                    'The [Robustness Assessment Tool](journey:robustness-guide) guide explains the '
                    'configuration file, the attacks to choose and how to read the report.',
                ],
                'result': 'When the test finishes you see a report of how much each attack degrades your model.',
            },
            {
                'title': 'Review the results',
                'body': [
                    'The Results tab of Trustworthiness Assessments lists every assessment of your projects '
                    'with its status and a summary of the findings.',
                ],
                'link': {'label': 'Trustworthiness Assessments', 'url_name': 'trustworthiness:trustworthiness'},
            },
        ],
    },
    {
        'slug': 'platform-at-a-glance',
        'group': 'reference',
        'title': 'Platform at a glance',
        'summary': 'What each part of the platform is, and when the guides use it.',
        'icon': 'fa-map',
        'audience': 'New users',
        'duration': 'About 5 minutes to read',
        'tools': 'Every part of the platform',
        'template': 'core/guides/platform-at-a-glance.html',
    },
    {
        'slug': 'custom-kernels',
        'group': 'reference',
        'title': 'Your own Python environments and kernels',
        'summary': 'Create your own Python environment in JupyterHub, install the packages and versions you '
                   'need and use it as a kernel in your notebooks.',
        'scenario': (
            'Nikos needs a newer version of a forecasting library than the one in the EnergyGuard '
            'kernel, and wants to install it without losing the packages the platform already provides.'
        ),
        'icon': 'fa-cubes',
        'audience': 'AI developers and data scientists',
        'duration': 'About 10 minutes',
        'tools': 'JupyterHub',
        'intro': [
            'Every notebook runs in a kernel. The default kernel, EnergyGuard (Python), already has the '
            'EnergyGuard SDK, pandas, PyTorch, Darts, MLflow, scikit-learn and more. This kernel is '
            'read-only, so everyone gets the same, tested versions.',
            'If you need other packages or versions, you can create your own environment. Each environment '
            'you create appears as a new kernel. It is saved in your personal storage, so it is still there '
            'after your server stops and starts again.',
        ],
        'reference': (
            '# Create an environment with all EnergyGuard packages\n'
            'eg-new-kernel my-env\n'
            '\n'
            '# Create an empty environment\n'
            'eg-new-kernel my-env --clean\n'
            '\n'
            '# Add your own label in the launcher\n'
            'eg-new-kernel my-env --display-name "Forecasting"\n'
            '\n'
            '# Install a package (terminal)\n'
            '/home/jovyan/.local/envs/my-env/bin/pip install <package>\n'
            '\n'
            '# Install a package (notebook cell)\n'
            '!/home/jovyan/.local/envs/my-env/bin/pip install <package>\n'
            '\n'
            '# Add the EnergyGuard SDK to a clean environment\n'
            '/home/jovyan/.local/envs/my-env/bin/pip install /opt/energyguard-sdk/energyguard_sdk-*.whl mlflow==3.8.1\n'
            '\n'
            '# Activate it in a terminal\n'
            'source /home/jovyan/.local/envs/my-env/bin/activate\n'
            '\n'
            '# List kernels\n'
            'eg-new-kernel --list\n'
            '\n'
            '# Delete an environment and its kernel\n'
            'eg-new-kernel --remove my-env'
        ),
        'steps': [
            {
                'title': 'Create an environment',
                'body': [
                    'Open a terminal (File › New › Terminal) and run one of the commands below. Each comment '
                    'says what you get and how the kernel is shown in the launcher. Then reload the '
                    'JupyterLab page (F5).',
                    'The environment is stored in the folder /home/jovyan/.local/envs/my-env. The launcher '
                    'always shows this real name first. Names may contain letters, digits, ., _ and -. The '
                    'names eg-default and python3 are reserved.',
                    'Based on EnergyGuard (the default): your environment uses every EnergyGuard package '
                    'without copying it, so it takes almost no space. A package you install there replaces '
                    'the EnergyGuard version only in your environment.',
                    'With --clean: nothing from EnergyGuard is included, not even the SDK (see "Add the '
                    'EnergyGuard SDK to a clean environment" below). Everything you install uses your disk '
                    'space. PyTorch alone is several hundred MB.',
                ],
                'code': (
                    '# Everything EnergyGuard has, plus your own packages\n'
                    '# Shown as: my-env (EnergyGuard)\n'
                    'eg-new-kernel my-env\n'
                    '\n'
                    '# The same, with your own label\n'
                    '# Shown as: my-env (Forecasting)\n'
                    'eg-new-kernel my-env --display-name "Forecasting"\n'
                    '\n'
                    '# An empty environment (only Python and pip)\n'
                    '# Shown as: my-env\n'
                    'eg-new-kernel my-env --clean'
                ),
                'result': 'The kernel appears in the launcher and under Kernel › Change Kernel.',
            },
            {
                'title': 'Install packages',
                'body': [
                    'Always use the full path to the pip of your environment, unless you have activated the '
                    'environment and you are working in the terminal.',
                ],
                'code': (
                    '# In a notebook cell\n'
                    '!/home/jovyan/.local/envs/my-env/bin/pip install <package>\n'
                    '\n'
                    '# In a terminal\n'
                    '/home/jovyan/.local/envs/my-env/bin/pip install <package>'
                ),
            },
            {
                'title': 'Use it in a notebook',
                'body': [
                    'For a new notebook, pick your kernel in the launcher. For an existing notebook, choose '
                    'Kernel › Change Kernel… and then your kernel.',
                ],
            },
        ],
        'extras': [
            {
                'title': 'Use it in a terminal',
                'body': [
                    'Activating an environment affects only that terminal window. Notebooks always use the '
                    'kernel chosen in the notebook, and a new terminal starts without any environment active.',
                ],
                'code': (
                    'source /home/jovyan/.local/envs/my-env/bin/activate   # the prompt now starts with (my-env)\n'
                    'pip install <package>                                 # inside an activated environment, plain pip works\n'
                    'python my_script.py\n'
                    'deactivate                                            # back to normal'
                ),
            },
            {
                'title': 'List or remove environments',
                'body': [
                    'If a name is taken ("Environment already exists"), choose another one or remove the '
                    'old environment first.',
                ],
                'code': (
                    'eg-new-kernel --list            # all kernels you can use\n'
                    'eg-new-kernel --remove my-env   # delete the kernel and its environment'
                ),
            },
            # mlflow==3.8.1, here and in 'reference': keep in step with the MLflow version of the
            # EnergyGuard kernel image.
            {
                'title': 'Add the EnergyGuard SDK to a clean environment',
                'body': [
                    'The SDK is what logs you in to MLflow automatically, without tokens to copy. '
                    'Environments based on EnergyGuard already have it. In a --clean environment, install it '
                    'from the package that ships with the server, together with MLflow.',
                    'mlflow==3.8.1 is the same version as in the EnergyGuard kernel, so it matches the MLflow '
                    'server. Restart the kernel afterwards.',
                ],
                'code': (
                    '# In a terminal\n'
                    '/home/jovyan/.local/envs/my-env/bin/pip install /opt/energyguard-sdk/energyguard_sdk-*.whl mlflow==3.8.1\n'
                    '\n'
                    '# Or in a notebook cell\n'
                    '!/home/jovyan/.local/envs/my-env/bin/pip install /opt/energyguard-sdk/energyguard_sdk-*.whl mlflow==3.8.1'
                ),
            },
        ],
        # The server's limits are also given in the limitations of 'quick-start': keep both in
        # step with the JupyterHub configuration.
        'notes': [
            'Resources: your server has 3 GB of memory and 1 CPU core, and no GPU, whichever kernel you use. '
            'If a notebook goes over 3 GB, its kernel is stopped and you run the notebook again from the top.',
            'PyTorch in your own environment: put torch.set_num_threads(1) at the top of the notebook. '
            'Otherwise PyTorch starts one thread per core of the whole machine and runs many times slower on '
            'your single core.',
            'Kernels share memory: every open kernel counts towards your 3 GB. Shut down the ones you do not '
            'need (Kernel › Shut Down All Kernels).',
            'Kernel not in the launcher? Reload the page. If it is still missing, check eg-new-kernel --list.',
        ],
    },
    {
        'slug': 'robustness-guide',
        'group': 'reference',
        'title': 'Robustness Assessment Tool',
        'summary': 'How the robustness test works, how to write its configuration file and how to read its '
                   'report.',
        'icon': 'fa-crosshairs',
        'audience': 'AI developers and data scientists',
        'duration': 'About 15 minutes to read',
        'tools': 'MLflow, Trustworthiness Assessments',
        'template': 'core/guides/robustness.html',
    },
]

JOURNEYS_BY_SLUG = {journey['slug']: journey for journey in JOURNEYS}

# The section of the documentation that lists every journey: its card on the Documentation
# page, and the URL names of its list and detail pages.
GUIDES = {
    'title': 'Guides',
    'description': 'End-to-end journeys, step-by-step guides and reference for the platform.',
    'icon': 'fa-book-open',
    'list_url': 'guides',
    'detail_url': 'guide_detail',
}

# The groups of the Guides page, in the order they are shown: title, description and icon.
GROUPS = {
    'journeys': {
        'title': 'End-to-end journeys',
        'description': 'Complete walkthroughs on sample data, from a dataset to a tracked and assessed model.',
        'icon': 'fa-graduation-cap',
    },
    'howto': {
        'title': 'How-to guides',
        'description': 'Step-by-step guides for common tasks, one task each.',
        'icon': 'fa-bars-staggered',
    },
    'reference': {
        'title': 'Reference',
        'description': 'Details to look up when you need them: environments, kernels and assessment tools.',
        'icon': 'fa-book',
    },
}

# The end-to-end journey the dashboard suggests to users who do not know where to start.
QUICK_START_SLUG = 'quick-start'


INLINE_LINK = re.compile(r'\[([^\]]+)\]\(([^)\s]+)\)')
INLINE_BOLD = re.compile(r'\*\*(.+?)\*\*')

JOURNEY_FIELDS = {
    'slug', 'group', 'title', 'summary', 'scenario', 'icon', 'audience', 'duration', 'tools',
    'steps', 'intro', 'limitations', 'reference', 'extras', 'notes', 'template',
}
STEP_FIELDS = {'title', 'body', 'optional', 'link', 'code', 'images', 'notebook', 'result', 'part'}
PART_FIELDS = {'label', 'title', 'duration'}
EXTRA_FIELDS = {'title', 'body', 'code'}
# The fields that hold a list of paragraphs, rendered with their inline links
PARAGRAPH_FIELDS = ('intro', 'limitations', 'notes')


def _check_paragraphs(where, paragraphs):
    # A string here would be shown one character per paragraph
    if not isinstance(paragraphs, list) or not all(isinstance(p, str) for p in paragraphs):
        raise ImproperlyConfigured(f"{where} must be a list of strings")


def _check_fields(where, item, allowed):
    unknown = set(item) - allowed
    if unknown:
        raise ImproperlyConfigured(f"{where} has unknown fields: {sorted(unknown)}")


def _paragraphs(journey):
    """Every paragraph of `journey` that can hold an inline link."""
    for step in journey.get('steps', []):
        yield from step.get('body', [])
    for extra in journey.get('extras', []):
        yield from extra.get('body', [])
    for field in PARAGRAPH_FIELDS:
        yield from journey.get(field, [])


def _validate_journeys(journeys):
    slugs = set()
    for journey in journeys:
        slug = journey.get('slug')
        if not slug or slug in slugs:
            raise ImproperlyConfigured(f"JOURNEYS has a missing or duplicate slug: {slug!r}")
        slugs.add(slug)
        where = f"JOURNEYS['{slug}']"
        _check_fields(where, journey, JOURNEY_FIELDS)
        if journey.get('group') not in GROUPS:
            raise ImproperlyConfigured(f"{where} has an unknown group: {journey.get('group')!r}")
        # A template replaces the steps: a journey has one or the other, so that no step
        # is written and then never shown.
        if journey.get('template'):
            if 'steps' in journey:
                raise ImproperlyConfigured(f"{where} has both a template and steps")
            try:
                get_template(journey['template'])
            except TemplateDoesNotExist:
                raise ImproperlyConfigured(f"{where} has an unknown template: {journey['template']!r}")
        elif not journey.get('steps'):
            raise ImproperlyConfigured(f"{where} has no steps")
        part_labels = set()
        for step in journey.get('steps', []):
            step_where = f"{where} step {step.get('title')!r}"
            _check_fields(step_where, step, STEP_FIELDS)
            _check_paragraphs(f"{step_where} body", step.get('body', []))
            if not isinstance(step.get('notebook', ''), str):
                raise ImproperlyConfigured(f"{step_where}['notebook'] must be a string")
            if 'part' in step:
                part = step['part']
                if not isinstance(part, dict):
                    raise ImproperlyConfigured(f"{step_where}['part'] must be a dict")
                _check_fields(f"{step_where} part", part, PART_FIELDS)
                if not part.get('label') or not part.get('title'):
                    raise ImproperlyConfigured(f"{step_where}['part'] needs a label and a title")
                # The label gives the heading its id, for "On this page"
                if part['label'] in part_labels:
                    raise ImproperlyConfigured(f"{where} has two parts labelled {part['label']!r}")
                part_labels.add(part['label'])
        # A journey in parts starts with one, so that no step is left outside a part
        if part_labels and 'part' not in journey['steps'][0]:
            raise ImproperlyConfigured(f"{where} has parts but its first step starts none")
        if not isinstance(journey.get('extras', []), list):
            raise ImproperlyConfigured(f"{where}['extras'] must be a list")
        for extra in journey.get('extras', []):
            _check_fields(f"{where} extra {extra.get('title')!r}", extra, EXTRA_FIELDS)
            if not extra.get('title'):
                raise ImproperlyConfigured(f"{where} has an extra with no title")
            _check_paragraphs(f"{where} extra {extra['title']!r} body", extra.get('body', []))
        for field in PARAGRAPH_FIELDS:
            _check_paragraphs(f"{where}['{field}']", journey.get(field, []))
        if not isinstance(journey.get('reference', ''), str):
            raise ImproperlyConfigured(f"{where}['reference'] must be a string")
    # Links to other journeys are checked here, once every slug is known, so that a typo
    # stops the start-up rather than leaving a plain-text "link" on the page. Links to
    # pages of the platform cannot be: the URLconf is not loaded yet (see core/tests.py).
    for journey in journeys:
        for paragraph in _paragraphs(journey):
            for _label, target in INLINE_LINK.findall(paragraph):
                if target.startswith('journey:') and target.split(':', 1)[1] not in slugs:
                    raise ImproperlyConfigured(
                        f"JOURNEYS['{journey['slug']}'] links to an unknown journey: {target!r}"
                    )
    quick_start = next((journey for journey in journeys if journey['slug'] == QUICK_START_SLUG), None)
    if quick_start is None or quick_start['group'] != 'journeys':
        raise ImproperlyConfigured(f"QUICK_START_SLUG {QUICK_START_SLUG!r} is not an end-to-end journey in JOURNEYS")


_validate_journeys(JOURNEYS)


def journey_url(journey):
    """The detail page of `journey`."""
    return reverse(GUIDES['detail_url'], args=[journey['slug']])


def quick_start_url():
    return journey_url(JOURNEYS_BY_SLUG[QUICK_START_SLUG])


def sections():
    """The sections of the documentation that list journeys, for the Documentation page."""
    return [GUIDES]


def _inline_url(target):
    if target.startswith('journey:'):
        slug = target.split(':', 1)[1]
        if slug not in JOURNEYS_BY_SLUG:
            raise NoReverseMatch(f'unknown journey {slug!r}')
        return journey_url(JOURNEYS_BY_SLUG[slug])
    return reverse(target)


def _render_paragraph(text):
    """A body paragraph as HTML: escaped text, with its [text](target) links resolved and
    its **text** in bold. A link whose target does not resolve is shown as plain text (and logged)."""
    def plain(segment):
        return INLINE_BOLD.sub(r'<strong>\1</strong>', escape(segment))

    parts, position = [], 0
    for match in INLINE_LINK.finditer(text):
        parts.append(plain(text[position:match.start()]))
        label, target = match.groups()
        try:
            parts.append(format_html('<a href="{}">{}</a>', _inline_url(target), label))
        except NoReverseMatch:
            logger.exception("Journey text links to an unknown target %r", target)
            parts.append(escape(label))
        position = match.end()
    parts.append(plain(text[position:]))
    return mark_safe(''.join(parts))


def _with_links(steps):
    """Steps with their link URLs resolved and their paragraphs rendered. A link whose
    URL name does not resolve is left out (and logged) rather than breaking the page.
    A part gets the id of its heading, and the step before a part `ends_part`, so that
    its bottom border does not double the line under the part's heading."""
    resolved = []
    for position, step in enumerate(steps):
        step = dict(step)
        step['body'] = [_render_paragraph(paragraph) for paragraph in step.get('body', [])]
        if step.get('part'):
            step['part'] = {**step['part'], 'id': f"part-{slugify(step['part']['label'])}"}
        step['ends_part'] = position + 1 < len(steps) and 'part' in steps[position + 1]
        link = step.get('link')
        if link:
            try:
                step['link'] = {**link, 'url': reverse(link['url_name'], kwargs=link.get('kwargs'))}
            except NoReverseMatch:
                logger.exception("Journey step %r links to an unknown URL name %r", step['title'], link['url_name'])
                step['link'] = None
        resolved.append(step)
    return resolved


def _group_journeys(group):
    return [journey for journey in JOURNEYS if journey['group'] == group]


def _next_journey(journey):
    """The journey after `journey` in its own group, or None for the last one."""
    siblings = _group_journeys(journey['group'])
    position = [sibling['slug'] for sibling in siblings].index(journey['slug'])
    return siblings[position + 1] if position + 1 < len(siblings) else None


def _next_group(group):
    """The group after `group` in GROUPS, with its key, or None for the last one."""
    keys = list(GROUPS)
    position = keys.index(group)
    if position + 1 == len(keys):
        return None
    key = keys[position + 1]
    return {'key': key, **GROUPS[key]}


@login_required
def journeys(request):
    return render(request, 'core/journeys.html', {
        'show_sidebar': True,
        'active_navbar_page': 'documentation',
        'section': GUIDES,
        'groups': [
            {'key': key, **group, 'journeys': _group_journeys(key)}
            for key, group in GROUPS.items()
        ],
    })


@login_required
def journey_detail(request, slug):
    journey = JOURNEYS_BY_SLUG.get(slug)
    if journey is None:
        raise Http404
    next_journey = _next_journey(journey)
    return render(request, journey.get('template', 'core/journey-detail.html'), {
        'show_sidebar': True,
        'active_navbar_page': 'documentation',
        'section': GUIDES,
        'journey': journey,
        'intro': [_render_paragraph(paragraph) for paragraph in journey.get('intro', [])],
        'limitations': [_render_paragraph(paragraph) for paragraph in journey.get('limitations', [])],
        'steps': _with_links(journey.get('steps', [])),
        'extras': [
            {**extra, 'body': [_render_paragraph(paragraph) for paragraph in extra.get('body', [])]}
            for extra in journey.get('extras', [])
        ],
        'notes': [_render_paragraph(paragraph) for paragraph in journey.get('notes', [])],
        'next_journey': next_journey,
        # The last journey of a group leads on to the next group of the Guides page instead.
        'next_group': None if next_journey else _next_group(journey['group']),
    })
