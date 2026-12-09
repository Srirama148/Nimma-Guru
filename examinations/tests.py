from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from courses.models import Course, CourseCategory, Enrollment, Subject
from examinations.models import ExamAssignment, ExamAttempt, ExamQuestion, Examination


class ExaminationFlowTests(TestCase):
    def setUp(self):
        self.teacher = User.objects.create_user(
            username="teacher1",
            email="teacher1@example.com",
            password="strongpass123",
            role=User.Role.TEACHER,
            teacher_status=User.TeacherStatus.APPROVED,
        )
        self.student = User.objects.create_user(
            username="student1",
            email="student1@example.com",
            password="strongpass123",
            role=User.Role.STUDENT,
        )
        self.other_student = User.objects.create_user(
            username="student2",
            email="student2@example.com",
            password="strongpass123",
            role=User.Role.STUDENT,
        )
        self.category = CourseCategory.objects.create(name="Exams")
        self.subject = Subject.objects.create(
            name="Database Fundamentals",
            subject_code="DB101",
            department="CSE",
            semester=3,
        )
        self.course = Course.objects.create(
            title="DB Basics",
            description="Test course",
            category=self.category,
            subject=self.subject,
            teacher=self.teacher,
            difficulty_level=Course.DifficultyLevel.BEGINNER,
            duration="4 weeks",
            status=Course.Status.PUBLISHED,
        )
        Enrollment.objects.create(student=self.student, course=self.course)

    def test_teacher_can_create_exam_for_own_course(self):
        self.client.force_login(self.teacher)
        response = self.client.post(
            reverse("examinations:create_exam"),
            {
                "title": "Midterm Exam",
                "course": self.course.pk,
                "description": "Midterm exam for DB basics.",
                "duration_minutes": "45",
                "passing_percentage": "50",
                "max_attempts": "2",
                "status": Examination.Status.DRAFT,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Examination.objects.filter(title="Midterm Exam", teacher=self.teacher).exists())

    def test_student_access_is_restricted_to_enrolled_courses(self):
        self.client.force_login(self.student)
        exam = Examination.objects.create(
            title="Published Exam",
            description="Published test.",
            teacher=self.teacher,
            course=self.course,
            subject=self.subject,
            semester=self.subject.semester,
            duration_minutes=30,
            passing_percentage=50,
            status=Examination.Status.PUBLISHED,
            max_attempts=1,
        )
        ExamAssignment.objects.create(
            exam=exam,
            course=self.course,
            student=self.student,
            teacher=self.teacher,
            status=ExamAssignment.Status.ACTIVE,
        )
        response = self.client.get(reverse("examinations:exam_list"))
        self.assertContains(response, "Published Exam")
        self.assertEqual(response.status_code, 200)

    def test_teacher_cannot_create_exam_for_unowned_course(self):
        other_teacher = User.objects.create_user(
            username="teacher2",
            email="teacher2@example.com",
            password="strongpass123",
            role=User.Role.TEACHER,
            teacher_status=User.TeacherStatus.APPROVED,
        )
        other_course = Course.objects.create(
            title="Other Course",
            description="Other course.",
            category=self.category,
            subject=self.subject,
            teacher=other_teacher,
            difficulty_level=Course.DifficultyLevel.BEGINNER,
            duration="4 weeks",
            status=Course.Status.PUBLISHED,
        )
        self.client.force_login(self.teacher)
        response = self.client.post(
            reverse("examinations:create_exam"),
            {
                "title": "Not allowed",
                "course": other_course.pk,
                "description": "Should fail.",
                "duration_minutes": "30",
                "passing_percentage": "50",
                "max_attempts": "1",
                "status": Examination.Status.DRAFT,
            },
        )
        self.assertContains(response, "valid course")
        self.assertFalse(Examination.objects.filter(title="Not allowed").exists())

    def test_question_form_exposes_question_type_and_difficulty_choices(self):
        self.client.force_login(self.teacher)
        exam = Examination.objects.create(
            title="Question form exam",
            description="Test exam",
            teacher=self.teacher,
            course=self.course,
            subject=self.subject,
            semester=self.subject.semester,
            duration_minutes=30,
            passing_percentage=50,
            status=Examination.Status.DRAFT,
            max_attempts=1,
        )
        response = self.client.get(reverse("examinations:manage_questions", args=(exam.pk,)))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="mcq"')
        self.assertContains(response, 'value="true_false"')
        self.assertContains(response, 'value="easy"')
        self.assertContains(response, 'value="medium"')
        self.assertContains(response, 'value="hard"')

    def test_mcq_question_with_all_four_options_saves_correctly(self):
        self.client.force_login(self.teacher)
        exam = Examination.objects.create(
            title="MCQ exam",
            description="MCQ validation test",
            teacher=self.teacher,
            course=self.course,
            subject=self.subject,
            semester=self.subject.semester,
            duration_minutes=30,
            passing_percentage=50,
            status=Examination.Status.DRAFT,
            max_attempts=1,
        )
        response = self.client.post(
            reverse("examinations:question_create", args=(exam.pk,)),
            {
                "question_type": ExamQuestion.QuestionType.MCQ,
                "question_text": "Which database model is relational?",
                "option_a": "MySQL",
                "option_b": "MongoDB",
                "option_c": "Cassandra",
                "option_d": "Redis",
                "mcq_correct_answer": "A",
                "marks": "2",
                "difficulty": ExamQuestion.Difficulty.EASY,
            },
        )
        self.assertEqual(response.status_code, 302)
        question = exam.questions.get()
        self.assertEqual(question.option_a, "MySQL")
        self.assertEqual(question.option_b, "MongoDB")
        self.assertEqual(question.option_c, "Cassandra")
        self.assertEqual(question.option_d, "Redis")
        self.assertEqual(question.correct_answer, "A")

    def test_true_false_questions_save_the_correct_answer_value(self):
        self.client.force_login(self.teacher)
        exam = Examination.objects.create(
            title="True False exam",
            description="True False test",
            teacher=self.teacher,
            course=self.course,
            subject=self.subject,
            semester=self.subject.semester,
            duration_minutes=30,
            passing_percentage=50,
            status=Examination.Status.DRAFT,
            max_attempts=1,
        )
        response = self.client.post(
            reverse("examinations:question_create", args=(exam.pk,)),
            {
                "question_type": ExamQuestion.QuestionType.TRUE_FALSE,
                "question_text": "The moon is a planet.",
                "option_a": "True",
                "option_b": "False",
                "correct_answer": "FALSE",
                "marks": "2",
                "difficulty": ExamQuestion.Difficulty.EASY,
            },
        )
        self.assertEqual(response.status_code, 302)
        question = exam.questions.get()
        self.assertEqual(question.question_type, ExamQuestion.QuestionType.TRUE_FALSE)
        self.assertEqual(question.correct_answer, "FALSE")
        self.assertEqual(question.difficulty, ExamQuestion.Difficulty.EASY)

    def test_student_can_start_and_submit_exam(self):
        self.client.force_login(self.student)
        exam = Examination.objects.create(
            title="Database Quiz",
            description="Test exam",
            teacher=self.teacher,
            course=self.course,
            subject=self.subject,
            semester=self.subject.semester,
            duration_minutes=30,
            passing_percentage=50,
            status=Examination.Status.PUBLISHED,
            max_attempts=2,
        )
        ExamAssignment.objects.create(
            exam=exam,
            course=self.course,
            student=self.student,
            teacher=self.teacher,
            status=ExamAssignment.Status.ACTIVE,
        )
        ExamQuestion.objects.create(
            examination=exam,
            question_text="Which statement stores data?",
            option_a="Database",
            option_b="Laptop",
            option_c="Chair",
            option_d="Book",
            correct_answer="A",
            marks=10,
            order=1,
        )

        response = self.client.post(reverse("examinations:start_exam", args=(exam.pk,)))
        self.assertEqual(response.status_code, 302)
        attempt = ExamAttempt.objects.get(examination=exam, student=self.student)
        self.client.post(
            reverse("examinations:save_answer", args=(attempt.pk,)),
            {"question_id": exam.questions.first().pk, "selected_answer": "A", "bookmark": "0"},
        )
        response = self.client.post(reverse("examinations:submit_exam", args=(attempt.pk,)))
        self.assertEqual(response.status_code, 302)
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, ExamAttempt.Status.SUBMITTED)
        self.assertEqual(attempt.score, 10)
        self.assertTrue(attempt.passed)

    def test_additional_question_types_are_saved_with_correct_configuration(self):
        self.client.force_login(self.teacher)
        exam = Examination.objects.create(
            title="Advanced Question Types",
            description="Question type coverage",
            teacher=self.teacher,
            course=self.course,
            subject=self.subject,
            semester=self.subject.semester,
            duration_minutes=30,
            passing_percentage=50,
            status=Examination.Status.DRAFT,
            max_attempts=1,
        )

        payloads = [
            {
                "question_type": ExamQuestion.QuestionType.MULTIPLE_SELECT,
                "question_text": "Select the prime numbers.",
                "option_a": "2",
                "option_b": "4",
                "option_c": "7",
                "option_d": "9",
                "correct_answer": ["A", "C"],
                "marks": "3",
                "difficulty": ExamQuestion.Difficulty.MEDIUM,
            },
            {
                "question_type": ExamQuestion.QuestionType.FILL_IN_THE_BLANKS,
                "question_text": "The capital of France is ______.",
                "answer_key": "Paris|France",
                "marks": "2",
                "difficulty": ExamQuestion.Difficulty.EASY,
            },
            {
                "question_type": ExamQuestion.QuestionType.SHORT_ANSWER,
                "question_text": "State a benefit of exercise.",
                "answer_key": "Improves health and fitness.",
                "marks": "4",
                "difficulty": ExamQuestion.Difficulty.MEDIUM,
            },
            {
                "question_type": ExamQuestion.QuestionType.LONG_ANSWER,
                "question_text": "Explain sustainable living.",
                "answer_key": "Discuss environmental habits.",
                "marks": "5",
                "difficulty": ExamQuestion.Difficulty.HARD,
            },
            {
                "question_type": ExamQuestion.QuestionType.DESCRIPTIVE,
                "question_text": "Compare two leadership styles.",
                "answer_key": "Include examples and conclusion.",
                "marks": "6",
                "difficulty": ExamQuestion.Difficulty.HARD,
            },
            {
                "question_type": ExamQuestion.QuestionType.MATCH_THE_FOLLOWING,
                "question_text": "Match capitals to countries.",
                "match_left": ["France", "Japan"],
                "match_right": ["Paris", "Tokyo"],
                "marks": "3",
                "difficulty": ExamQuestion.Difficulty.MEDIUM,
            },
            {
                "question_type": ExamQuestion.QuestionType.NUMERICAL,
                "question_text": "What is 12 x 7?",
                "answer_key": "84",
                "numerical_tolerance": "1",
                "marks": "2",
                "difficulty": ExamQuestion.Difficulty.EASY,
            },
        ]

        for payload in payloads:
            response = self.client.post(
                reverse("examinations:question_create", args=(exam.pk,)),
                payload,
            )
            self.assertEqual(response.status_code, 302)

        self.assertEqual(exam.questions.count(), 7)
        self.assertEqual(exam.questions.filter(question_type=ExamQuestion.QuestionType.MULTIPLE_SELECT).count(), 1)
        self.assertEqual(exam.questions.filter(question_type=ExamQuestion.QuestionType.FILL_IN_THE_BLANKS).count(), 1)
        self.assertEqual(exam.questions.filter(question_type=ExamQuestion.QuestionType.SHORT_ANSWER).count(), 1)
        self.assertEqual(exam.questions.filter(question_type=ExamQuestion.QuestionType.LONG_ANSWER).count(), 1)
        self.assertEqual(exam.questions.filter(question_type=ExamQuestion.QuestionType.DESCRIPTIVE).count(), 1)
        self.assertEqual(exam.questions.filter(question_type=ExamQuestion.QuestionType.MATCH_THE_FOLLOWING).count(), 1)
        self.assertEqual(exam.questions.filter(question_type=ExamQuestion.QuestionType.NUMERICAL).count(), 1)

        match_question = exam.questions.get(question_type=ExamQuestion.QuestionType.MATCH_THE_FOLLOWING)
        self.assertEqual(match_question.options["pairs"][0]["left"], "France")
        self.assertEqual(match_question.options["pairs"][0]["right"], "Paris")

        numerical_question = exam.questions.get(question_type=ExamQuestion.QuestionType.NUMERICAL)
        self.assertEqual(float(numerical_question.options["tolerance"]), 1.0)

    def test_student_submission_supports_non_mcq_question_types(self):
        self.client.force_login(self.student)
        exam = Examination.objects.create(
            title="All Question Types Exam",
            description="All question type exercise",
            teacher=self.teacher,
            course=self.course,
            subject=self.subject,
            semester=self.subject.semester,
            duration_minutes=30,
            passing_percentage=50,
            status=Examination.Status.PUBLISHED,
            max_attempts=1,
        )
        ExamAssignment.objects.create(
            exam=exam,
            course=self.course,
            student=self.student,
            teacher=self.teacher,
            status=ExamAssignment.Status.ACTIVE,
        )
        multiple_select = ExamQuestion.objects.create(
            examination=exam,
            question_type=ExamQuestion.QuestionType.MULTIPLE_SELECT,
            question_text="Select the even numbers.",
            option_a="2",
            option_b="3",
            option_c="6",
            option_d="7",
            correct_answer="A,C",
            marks=3,
            order=1,
        )
        fill_blank = ExamQuestion.objects.create(
            examination=exam,
            question_type=ExamQuestion.QuestionType.FILL_IN_THE_BLANKS,
            question_text="The capital of Japan is ______.",
            answer_key="Tokyo",
            marks=2,
            order=2,
        )
        short_answer = ExamQuestion.objects.create(
            examination=exam,
            question_type=ExamQuestion.QuestionType.SHORT_ANSWER,
            question_text="What is teamwork?",
            answer_key="Working together to achieve a goal.",
            marks=4,
            order=3,
        )
        long_answer = ExamQuestion.objects.create(
            examination=exam,
            question_type=ExamQuestion.QuestionType.LONG_ANSWER,
            question_text="Describe a healthy routine.",
            answer_key="A routine with exercise, sleep, and balanced meals.",
            marks=5,
            order=4,
        )
        descriptive = ExamQuestion.objects.create(
            examination=exam,
            question_type=ExamQuestion.QuestionType.DESCRIPTIVE,
            question_text="Explain the importance of time management.",
            answer_key="Time management improves productivity and reduces stress.",
            marks=6,
            order=5,
        )
        match_question = ExamQuestion.objects.create(
            examination=exam,
            question_type=ExamQuestion.QuestionType.MATCH_THE_FOLLOWING,
            question_text="Match city to country.",
            answer_key="Rome=Italy|Paris=France",
            options={"pairs": [{"left": "Rome", "right": "Italy"}, {"left": "Paris", "right": "France"}]},
            marks=3,
            order=6,
        )
        numerical = ExamQuestion.objects.create(
            examination=exam,
            question_type=ExamQuestion.QuestionType.NUMERICAL,
            question_text="Calculate 9 + 6.",
            answer_key="15",
            options={"tolerance": 0.5},
            marks=2,
            order=7,
        )

        response = self.client.post(reverse("examinations:start_exam", args=(exam.pk,)))
        self.assertEqual(response.status_code, 302)
        attempt = ExamAttempt.objects.get(examination=exam, student=self.student)

        self.client.post(
            reverse("examinations:save_answer", args=(attempt.pk,)),
            {"question_id": multiple_select.pk, "selected_answer": ["A", "C"], "bookmark": "0"},
        )
        self.client.post(
            reverse("examinations:save_answer", args=(attempt.pk,)),
            {"question_id": fill_blank.pk, "answer_text": "Tokyo", "bookmark": "0"},
        )
        self.client.post(
            reverse("examinations:save_answer", args=(attempt.pk,)),
            {"question_id": short_answer.pk, "answer_text": "Working together to achieve a goal.", "bookmark": "0"},
        )
        self.client.post(
            reverse("examinations:save_answer", args=(attempt.pk,)),
            {"question_id": long_answer.pk, "answer_text": "A healthy routine includes exercise, sleep, and balanced meals.", "bookmark": "0"},
        )
        self.client.post(
            reverse("examinations:save_answer", args=(attempt.pk,)),
            {"question_id": descriptive.pk, "answer_text": "Time management helps improve productivity and reduce stress.", "bookmark": "0"},
        )
        self.client.post(
            reverse("examinations:save_answer", args=(attempt.pk,)),
            {"question_id": match_question.pk, "match_left": ["Rome", "Paris"], "match_right": ["Italy", "France"], "bookmark": "0"},
        )
        self.client.post(
            reverse("examinations:save_answer", args=(attempt.pk,)),
            {"question_id": numerical.pk, "answer_text": "15", "bookmark": "0"},
        )

        response = self.client.post(reverse("examinations:submit_exam", args=(attempt.pk,)))
        self.assertEqual(response.status_code, 302)
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, ExamAttempt.Status.SUBMITTED)
        self.assertEqual(attempt.answers.count(), 7)

    def test_teacher_can_select_and_publish_a_question_set_for_the_exam(self):
        self.client.force_login(self.teacher)
        exam = Examination.objects.create(
            title="Selected Question Set",
            description="Question set selection",
            teacher=self.teacher,
            course=self.course,
            subject=self.subject,
            semester=self.subject.semester,
            duration_minutes=30,
            passing_percentage=50,
            status=Examination.Status.DRAFT,
            max_attempts=1,
        )
        questions = []
        for index in range(1, 6):
            questions.append(
                ExamQuestion.objects.create(
                    examination=exam,
                    question_text=f"Question {index}?",
                    option_a="A",
                    option_b="B",
                    option_c="C",
                    option_d="D",
                    correct_answer="A",
                    marks=index,
                    order=index,
                )
            )

        response = self.client.post(
            reverse("examinations:select_question_set", args=(exam.pk,)),
            {
                "question_count": "3",
                "selection_mode": "manual",
                "selected_question_ids": [str(questions[0].pk), str(questions[1].pk), str(questions[2].pk)],
            },
        )
        self.assertEqual(response.status_code, 302)
        exam.refresh_from_db()
        self.assertEqual(exam.active_question_set.selected_count, 3)
        self.assertEqual(exam.active_question_set.total_marks, 6)
        self.assertEqual(exam.total_marks, 6)

        response = self.client.post(
            reverse("examinations:manage_questions", args=(exam.pk,)),
            {"action": "publish"},
        )
        self.assertEqual(response.status_code, 302)
        exam.refresh_from_db()
        self.assertEqual(exam.status, Examination.Status.PUBLISHED)

    def test_student_dashboard_hides_unassigned_published_exams(self):
        exam = Examination.objects.create(
            title="Unassigned Exam",
            description="Only assigned students should see this exam.",
            teacher=self.teacher,
            course=self.course,
            subject=self.subject,
            semester=self.subject.semester,
            duration_minutes=30,
            passing_percentage=50,
            status=Examination.Status.PUBLISHED,
            max_attempts=1,
        )
        ExamQuestion.objects.create(
            examination=exam,
            question_text="Test question",
            option_a="A",
            option_b="B",
            option_c="C",
            option_d="D",
            correct_answer="A",
            marks=5,
            order=1,
        )

        self.client.force_login(self.student)
        response = self.client.get(reverse("examinations:exam_list"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Unassigned Exam")

        response = self.client.post(reverse("examinations:start_exam", args=(exam.pk,)))
        self.assertRedirects(response, reverse("examinations:exam_list"))

    def test_student_dashboard_only_lists_assigned_examinations(self):
        exam = Examination.objects.create(
            title="Assigned Exam",
            description="Only assigned students should see this",
            teacher=self.teacher,
            course=self.course,
            subject=self.subject,
            semester=self.subject.semester,
            duration_minutes=30,
            passing_percentage=50,
            status=Examination.Status.PUBLISHED,
            max_attempts=1,
        )
        ExamQuestion.objects.create(
            examination=exam,
            question_text="Test question",
            option_a="A",
            option_b="B",
            option_c="C",
            option_d="D",
            correct_answer="A",
            marks=5,
            order=1,
        )

        ExamAssignment.objects.create(
            exam=exam,
            course=self.course,
            student=self.student,
            teacher=self.teacher,
            status=ExamAssignment.Status.ACTIVE,
        )

        self.client.force_login(self.student)
        response = self.client.get(reverse("examinations:exam_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Assigned Exam")

        self.client.force_login(self.other_student)
        response = self.client.get(reverse("examinations:exam_list"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Assigned Exam")

    def test_student_can_access_instructions_for_published_assigned_exam_when_enrollment_is_completed(self):
        exam = Examination.objects.create(
            title="Completed Enrollment Exam",
            description="Completed course enrollment should still allow access when the assignment is active.",
            teacher=self.teacher,
            course=self.course,
            subject=self.subject,
            semester=self.subject.semester,
            duration_minutes=30,
            passing_percentage=50,
            status=Examination.Status.PUBLISHED,
            max_attempts=1,
        )
        ExamQuestion.objects.create(
            examination=exam,
            question_text="What is a primary key?",
            option_a="A unique identifier",
            option_b="A table row",
            option_c="A foreign key",
            option_d="A column name",
            correct_answer="A",
            marks=5,
            order=1,
        )
        Enrollment.objects.filter(student=self.student, course=self.course).update(status=Enrollment.Status.COMPLETED)
        ExamAssignment.objects.create(
            exam=exam,
            course=self.course,
            student=self.student,
            teacher=self.teacher,
            status=ExamAssignment.Status.ACTIVE,
        )

        self.client.force_login(self.student)
        response = self.client.get(reverse("examinations:instructions", args=(exam.pk,)))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, exam.title)

        response = self.client.post(reverse("examinations:start_exam", args=(exam.pk,)))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(exam.attempts.filter(student=self.student, status=ExamAttempt.Status.IN_PROGRESS).exists())

        self.client.force_login(self.other_student)
        response = self.client.get(reverse("examinations:instructions", args=(exam.pk,)))
        self.assertEqual(response.status_code, 403)

        self.client.force_login(self.teacher)
        response = self.client.get(reverse("examinations:instructions", args=(exam.pk,)))
        self.assertEqual(response.status_code, 403)

        draft_exam = Examination.objects.create(
            title="Draft Access Check",
            description="Draft exam should remain protected.",
            teacher=self.teacher,
            course=self.course,
            subject=self.subject,
            semester=self.subject.semester,
            duration_minutes=30,
            passing_percentage=50,
            status=Examination.Status.DRAFT,
            max_attempts=1,
        )
        ExamQuestion.objects.create(
            examination=draft_exam,
            question_text="Draft question",
            option_a="A",
            option_b="B",
            option_c="C",
            option_d="D",
            correct_answer="A",
            marks=5,
            order=1,
        )
        ExamAssignment.objects.create(
            exam=draft_exam,
            course=self.course,
            student=self.student,
            teacher=self.teacher,
            status=ExamAssignment.Status.ACTIVE,
        )
        self.client.force_login(self.student)
        response = self.client.get(reverse("examinations:instructions", args=(draft_exam.pk,)))
        self.assertEqual(response.status_code, 403)

    def test_assign_students_lists_enrolled_students_separately_from_unassigned_ones(self):
        exam = Examination.objects.create(
            title="Course Assignment Exam",
            description="Teacher should see only enrolled students and separate assigned students.",
            teacher=self.teacher,
            course=self.course,
            subject=self.subject,
            semester=self.subject.semester,
            duration_minutes=30,
            passing_percentage=50,
            status=Examination.Status.DRAFT,
            max_attempts=1,
        )
        Enrollment.objects.create(student=self.other_student, course=self.course, status=Enrollment.Status.ACTIVE)

        ExamAssignment.objects.create(
            exam=exam,
            course=self.course,
            student=self.student,
            teacher=self.teacher,
            status=ExamAssignment.Status.ACTIVE,
        )

        self.client.force_login(self.teacher)
        response = self.client.get(reverse("examinations:assign_students", args=(exam.pk,)))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Eligible students")
        self.assertContains(response, "Already assigned")
        self.assertContains(response, self.other_student.get_full_name() or self.other_student.username)
        self.assertContains(response, self.student.get_full_name() or self.student.username)
        self.assertNotContains(response, "No eligible students are enrolled in this course.")
