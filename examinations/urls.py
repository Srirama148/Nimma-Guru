from django.urls import path

from . import views

app_name = "examinations"

urlpatterns = [
    path("", views.exam_list, name="exam_list"),
    path("create/", views.exam_create, name="create_exam"),
    path("manage/", views.teacher_exams, name="teacher_exams"),
    path("<int:pk>/questions/", views.exam_manage, name="manage_questions"),
    path("<int:pk>/question-set/", views.exam_select_question_set, name="select_question_set"),
    path("<int:pk>/preview/", views.exam_preview, name="preview_exam"),
    path("<int:pk>/assign-students/", views.exam_assign_students, name="assign_students"),
    path("<int:pk>/results/", views.exam_results, name="view_results"),
    path("<int:pk>/questions/new/", views.exam_question_edit, name="question_create"),
    path("<int:pk>/questions/<int:question_id>/edit/", views.exam_question_edit, name="question_edit"),
    path("<int:pk>/questions/<int:question_id>/delete/", views.exam_question_delete, name="question_delete"),
    path("<int:pk>/instructions/", views.exam_instructions, name="instructions"),
    path("<int:pk>/start/", views.exam_start, name="start_exam"),
    path("attempt/<int:attempt_id>/", views.exam_attempt, name="attempt"),
    path("attempt/<int:attempt_id>/save/", views.exam_save_answer, name="save_answer"),
    path("attempt/<int:attempt_id>/submit/", views.exam_submit, name="submit_exam"),
    path("results/<int:attempt_id>/", views.exam_result, name="result"),
    path("history/", views.exam_history, name="history"),
    path("analytics/", views.exam_analytics, name="analytics"),
    path("teacher-analytics/", views.teacher_analytics, name="teacher_analytics"),
    path("admin-analytics/", views.admin_analytics, name="admin_analytics"),
]
