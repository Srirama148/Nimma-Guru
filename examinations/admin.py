from django.contrib import admin

from .models import (
    ExamAnswer,
    ExamAssignment,
    ExamAttempt,
    ExamOption,
    ExamQuestion,
    ExamQuestionSet,
    ExamResult,
    Examination,
    QuestionEvaluation,
)


@admin.register(Examination)
class ExaminationAdmin(admin.ModelAdmin):
    list_display = ("title", "teacher", "course", "status", "passing_percentage", "max_attempts")
    list_filter = ("status", "teacher", "course")
    search_fields = ("title", "course__title", "teacher__username")


@admin.register(ExamQuestion)
class ExamQuestionAdmin(admin.ModelAdmin):
    list_display = ("examination", "order", "marks", "correct_answer")
    list_filter = ("examination",)
    search_fields = ("question_text",)


@admin.register(ExamQuestionSet)
class ExamQuestionSetAdmin(admin.ModelAdmin):
    list_display = ("exam", "title", "selection_mode", "selected_count", "total_marks", "is_active")
    list_filter = ("selection_mode", "is_active")
    search_fields = ("exam__title", "title")


@admin.register(ExamAssignment)
class ExamAssignmentAdmin(admin.ModelAdmin):
    list_display = ("exam", "student", "teacher", "status", "assignment_date")
    list_filter = ("status", "teacher", "course")
    search_fields = ("exam__title", "student__username", "teacher__username")


@admin.register(ExamAttempt)
class ExamAttemptAdmin(admin.ModelAdmin):
    list_display = ("student", "examination", "status", "score", "percentage", "passed")
    list_filter = ("status", "passed", "examination")
    search_fields = ("student__username", "examination__title")


@admin.register(ExamAnswer)
class ExamAnswerAdmin(admin.ModelAdmin):
    list_display = ("attempt", "question", "selected_answer", "is_correct", "is_bookmarked")
    list_filter = ("is_correct", "is_bookmarked")
    search_fields = ("question__question_text",)


@admin.register(ExamOption)
class ExamOptionAdmin(admin.ModelAdmin):
    list_display = ("question", "label", "is_correct", "order")
    list_filter = ("is_correct",)
    search_fields = ("question__question_text", "label")


@admin.register(ExamResult)
class ExamResultAdmin(admin.ModelAdmin):
    list_display = ("attempt", "marks_obtained", "percentage", "passed", "evaluation_status")
    list_filter = ("passed", "evaluation_status")
    search_fields = ("attempt__student__username", "attempt__examination__title")


@admin.register(QuestionEvaluation)
class QuestionEvaluationAdmin(admin.ModelAdmin):
    list_display = ("answer", "evaluator", "award_marks", "status")
    list_filter = ("status",)
    search_fields = ("answer__question__question_text", "evaluator__username")
