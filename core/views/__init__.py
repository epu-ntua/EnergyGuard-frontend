from .ai_models import (
    ai_models,
    deeptsf_detail,
    download_ai_model_notebook,
    load_ai_model_notebook,
    request_ai_model_access,
    tirex_detail,
)
from .dashboard import dashboard
from .hpc import hpc
from .journeys import journey_detail, journeys
from .public import (
    collaboration_hub,
    contact_form,
    documentation,
    error_does_not_exist,
    home,
)
from .wizard import BaseWizardView

__all__ = [
    "ai_models",
    "deeptsf_detail",
    "download_ai_model_notebook",
    "load_ai_model_notebook",
    "request_ai_model_access",
    "tirex_detail",
    "BaseWizardView",
    "collaboration_hub",
    "contact_form",
    "dashboard",
    "documentation",
    "error_does_not_exist",
    "home",
    "hpc",
    "journey_detail",
    "journeys",
]
