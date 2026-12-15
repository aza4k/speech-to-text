from django.contrib import admin
from django.urls import include, path, re_path
from django.views.generic import RedirectView
from rest_framework.routers import DefaultRouter

from protocol import views

router = DefaultRouter(trailing_slash=True)
router.register("recordings", views.RecordingViewSet, basename="recording")
router.register("utterances", views.UtteranceViewSet, basename="utterance")
router.register("speakers", views.SpeakerViewSet, basename="speaker")
router.register("voices", views.VoiceProfileViewSet, basename="voice")
router.register("live", views.LiveSessionViewSet, basename="live")

urlpatterns = [
    path("admin", RedirectView.as_view(url="/admin/", permanent=False)),
    path("admin/", admin.site.urls),
    path("api/auth/csrf/", views.csrf),
    path("api/auth/login/", views.login_view),
    path("api/auth/logout/", views.logout_view),
    path("api/auth/me/", views.me),
    path("api/auth/password/", views.change_password),
    path("api/stats/", views.stats),
    path("api/search/", views.global_search),
    path("api/", include(router.urls)),
    # Qolgan barcha yo'llar — React ilovasi (client-side routing)
    re_path(r"^(?!api(?:/|$)|admin(?:/|$)|static/|assets/).*$", views.spa_index),
]
