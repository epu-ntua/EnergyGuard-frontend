from django.urls import path
from django.views.generic import RedirectView
from core import views

urlpatterns = [
    path('', views.home, name='home'),
    path('home/', views.home, name='home'),
    path('collaboration-hub/', views.collaboration_hub, name='collaboration_hub'),
    path('documentation/', views.documentation, name='documentation'),
    path('documentation/guides/', views.journeys, name='guides'),
    path('documentation/guides/<slug:slug>/', views.journey_detail, name='guide_detail'),
    # The guides used to be split into Tutorials and How-to guides, and the how-to guides
    # were called "Getting Started" before that; keep old links working. Temporary (302)
    # redirects, so that browsers do not cache them if a path is used again.
    *[
        route
        for old in ('tutorials', 'how-to-guides', 'getting-started')
        for route in (
            path(f'documentation/{old}/', RedirectView.as_view(pattern_name='guides')),
            path(f'documentation/{old}/<slug:slug>/', RedirectView.as_view(pattern_name='guide_detail')),
        )
    ],
    path('contact-form/', views.contact_form, name='contact_form'),
    path('error-not-exist/<str:error>/', views.error_does_not_exist, name='error_does_not_exist'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('hpc/', views.hpc, name='hpc'),
    path('ai-models/', views.ai_models, name='ai_models'),
    path('ai-models/deeptsf/', views.deeptsf_detail, name='deeptsf_detail'),
    path('ai-models/tirex/', views.tirex_detail, name='tirex_detail'),
    path('ai-models/<slug:slug>/notebook/download/', views.download_ai_model_notebook, name='ai_model_notebook_download'),
    path('ai-models/<slug:slug>/notebook/load/', views.load_ai_model_notebook, name='ai_model_notebook_load'),
    path('ai-models/request-access/', views.request_ai_model_access, name='ai_model_request_access'),
]