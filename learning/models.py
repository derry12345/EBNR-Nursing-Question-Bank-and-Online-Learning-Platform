from django.conf import settings
from django.db import models


class Course(models.Model):
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class Chapter(models.Model):
    course = models.ForeignKey(
        Course,
        on_delete=models.CASCADE,
        related_name='chapters'
    )
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    order = models.PositiveIntegerField(default=1)
    cat_duration_minutes = models.PositiveIntegerField(
        default=0,
        help_text='CAT time limit in minutes. Use 0 for no time limit.',
    )

    class Meta:
        ordering = ['order']

    def __str__(self):
        return f"{self.course.name} - {self.title}"


class Lesson(models.Model):
    chapter = models.ForeignKey(
        Chapter,
        on_delete=models.CASCADE,
        related_name='lessons'
    )
    title = models.CharField(max_length=200)
    content = models.TextField()
    order = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ['order']

    def __str__(self):
        return f"{self.chapter.title} - {self.title}"


class Question(models.Model):
    chapter = models.ForeignKey(
        Chapter,
        on_delete=models.CASCADE,
        related_name='questions'
    )
    question_text = models.TextField()
    explanation = models.TextField(blank=True)
    difficulty = models.CharField(
        max_length=20,
        choices=[
            ('easy', 'Easy'),
            ('medium', 'Medium'),
            ('hard', 'Hard'),
        ],
        default='medium'
    )
    source_document = models.CharField(
        max_length=255,
        blank=True
    )
    source_page = models.PositiveIntegerField(
        null=True,
        blank=True
    )
    category = models.CharField(
        max_length=12,
        choices=[('practice', 'Practice Questions'), ('cat', 'Continuous Assessment Test (C.A.T)'), ('rat', 'Random Assessment Test (R.A.T)')],
        default='practice',
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.question_text[:80]


class Answer(models.Model):
    question = models.ForeignKey(
        Question,
        on_delete=models.CASCADE,
        related_name='answers'
    )
    answer_text = models.CharField(max_length=500)
    is_correct = models.BooleanField(default=False)

    def __str__(self):
        return self.answer_text[:80]

class PracticeAttempt(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="practice_attempts",
    )
    question = models.ForeignKey(
        Question,
        on_delete=models.CASCADE,
        related_name="practice_attempts",
    )
    is_correct = models.BooleanField(default=False)
    is_markable = models.BooleanField(default=False)
    answered_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-answered_at"]

    def __str__(self):
        return f"{self.user.username} - Question {self.question_id}"


class QuestionDocument(models.Model):
    CATEGORY_CHOICES = [
        ('practice', 'Practice Questions'),
        ('cat', 'Continuous Assessment Test (C.A.T)'),
        ('rat', 'Random Assessment Test (R.A.T)'),
    ]
    STATUS_CHOICES = [
        ('uploaded', 'Uploaded'),
        ('imported', 'Imported'),
        ('failed', 'Failed'),
    ]
    title = models.CharField(max_length=200)
    chapter = models.ForeignKey(Chapter, on_delete=models.PROTECT, related_name='question_documents')
    category = models.CharField(max_length=12, choices=CATEGORY_CHOICES)
    file = models.FileField(upload_to='question_documents/%Y/%m/')
    checksum = models.CharField(max_length=64, unique=True, blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='uploaded')
    imported_count = models.PositiveIntegerField(default=0)
    error_message = models.TextField(blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-uploaded_at']

    def __str__(self):
        return self.title

class RATQuestion(models.Model):
    QUESTION_TYPES = [
        ("mcq", "Multiple Choice"),
        ("sata", "Select All That Apply"),
        ("drag_drop", "Drag and Drop"),
        ("matrix", "Matrix"),
        ("dropdown", "Drop-down Cloze"),
        ("bow_tie", "Bow-Tie"),
        ("other", "Other"),
    ]

    document = models.ForeignKey(
        QuestionDocument,
        on_delete=models.CASCADE,
        related_name="rat_questions",
    )
    question_number = models.PositiveIntegerField()
    question_type = models.CharField(
        max_length=20,
        choices=QUESTION_TYPES,
        default="other",
    )
    case_context = models.TextField(blank=True)
    prompt = models.TextField()
    options = models.JSONField(default=list, blank=True)
    answer_data = models.JSONField(default=dict, blank=True)
    explanation = models.TextField(blank=True)
    raw_text = models.TextField()
    source_page = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["document_id", "question_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["document", "question_number"],
                name="unique_rat_question_per_document",
            )
        ]

    def __str__(self):
        return f"{self.document.title} - Question {self.question_number}"


class RATAttempt(models.Model):
    STATUS_CHOICES = [
        ("in_progress", "In Progress"),
        ("submitted", "Submitted"),
        ("expired", "Expired"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="rat_attempts",
    )
    document = models.ForeignKey(
        QuestionDocument,
        on_delete=models.PROTECT,
        related_name="rat_attempts",
    )
    started_at = models.DateTimeField()
    deadline_at = models.DateTimeField()
    submitted_at = models.DateTimeField(null=True, blank=True)
    cooldown_until = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="in_progress",
    )
    question_order = models.JSONField(default=list)
    total_questions = models.PositiveIntegerField(default=0)
    score = models.PositiveIntegerField(default=0)
    percentage = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0,
    )
    passed = models.BooleanField(default=False)

    class Meta:
        ordering = ["-started_at"]
        indexes = [
            models.Index(fields=["user", "document", "status"]),
            models.Index(fields=["deadline_at", "status"]),
        ]

    def __str__(self):
        return f"{self.user} - {self.document.title} - {self.status}"


class RATResponse(models.Model):
    attempt = models.ForeignKey(
        RATAttempt,
        on_delete=models.CASCADE,
        related_name="responses",
    )
    question = models.ForeignKey(
        RATQuestion,
        on_delete=models.PROTECT,
        related_name="rat_responses",
    )
    answer_data = models.JSONField(default=dict, blank=True)
    answered_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["attempt", "question"],
                name="unique_rat_response_per_question",
            )
        ]

    def __str__(self):
        return f"Attempt {self.attempt_id} - Question {self.question.question_number}"

