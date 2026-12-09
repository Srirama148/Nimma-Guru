from django.contrib import admin
from django.urls import include, path
from django.conf import settings
from django.conf.urls.static import static

from dashboard import views
from courses import views as course_views
from courses import learning_views
from materials import views as material_views
from ai_assistant import views as ai_views

urlpatterns = [
    path("", views.home, name="home"),
    path("about/", views.about, name="about"),
    path("courses/", course_views.course_list, name="courses"),
    path("courses/", include("courses.urls")),
    path("my-courses/", learning_views.my_courses, name="my_courses"),
    path("lessons/<int:lesson_id>/complete/", learning_views.lesson_complete, name="lesson_complete"),
    path("materials/", material_views.material_list, name="materials"),
    path("materials/", include("materials.urls")),
    path("ai/notes/", include("ai_assistant.notes_urls")),
    path("ai/quiz/", include("ai_assistant.quiz_urls")),
    path("ai/question-paper/", include("ai_assistant.question_paper_urls")),
    path("ai/chat/", include("ai_assistant.urls")),
    path("ai/status/", ai_views.ai_status, name="ai_status"),
    path("ai-assistant/", views.ai_assistant, name="ai_assistant"),
    path("exams/", include("examinations.urls", namespace="examinations")),
    path("certificates/", include("certificates.urls", namespace="certificates")),
    path("contact/", views.contact, name="contact"),
    path("dashboard/", include("dashboard.urls")),
    path("", include("accounts.urls")),
    path("admin/", admin.site.urls),
]

handler404 = "dashboard.views.page_not_found"

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
