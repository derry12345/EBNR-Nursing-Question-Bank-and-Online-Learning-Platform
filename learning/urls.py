
from django.urls import path
from . import views
from . import rat_views

app_name = "learning"

urlpatterns = [
    path("rat/", rat_views.rat_list, name="rat_list"),
    path("rat/<int:document_id>/start/", rat_views.rat_start, name="rat_start"),
    path("rat/attempt/<int:attempt_id>/", rat_views.rat_attempt, name="rat_attempt"),
    path("rat/attempt/<int:attempt_id>/save/", rat_views.rat_save_answer, name="rat_save_answer"),
    path("rat/attempt/<int:attempt_id>/submit/", rat_views.rat_submit, name="rat_submit"),
    path("rat/attempt/<int:attempt_id>/results/", rat_views.rat_results, name="rat_results"),
    path("rat/history/", rat_views.rat_history, name="rat_history"),

    path("assessments/<str:category>/", views.assessment_list, name="assessment_list"),
    path("", views.course_list, name="course_list"),
    path(
        "course/<int:course_id>/",
        views.course_detail,
        name="course_detail",
    ),
    path(
        "lesson/<int:lesson_id>/",
        views.lesson_detail,
        name="lesson_detail",
    ),
    path(
        "chapter/<int:chapter_id>/practice/",
        views.chapter_practice,
        name="chapter_practice",
    ),
]
