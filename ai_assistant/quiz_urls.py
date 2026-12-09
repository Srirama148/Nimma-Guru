from django.urls import path

from . import views


app_name = "ai_quiz"

urlpatterns = [
	path("", views.quiz_home, name="generator"),
	path("generate/", views.generate_ai_quiz, name="generate"),
	path("history/", views.quiz_history, name="history"),
	path("<int:pk>/attempt/", views.quiz_attempt, name="attempt"),
	path("<int:pk>/submit/", views.submit_ai_quiz, name="submit"),
	path("results/<int:attempt_id>/", views.quiz_result, name="result"),
]
