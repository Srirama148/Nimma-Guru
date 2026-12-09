from django.urls import path

from . import views


app_name = "question_papers"

urlpatterns = [
	path("", views.question_paper_home, name="home"),
	path("upload/", views.question_paper_upload, name="upload"),
	path("history/", views.question_paper_history, name="history"),
	path("<int:pk>/questions/", views.question_paper_questions, name="questions"),
	path("<int:pk>/generate/", views.generate_question_paper_answers, name="generate"),
	path("<int:pk>/answers/", views.question_paper_answers, name="answers"),
	path("<int:pk>/delete/", views.delete_question_paper, name="delete"),
]
