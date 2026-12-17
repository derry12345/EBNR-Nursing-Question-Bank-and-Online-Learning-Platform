
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.shortcuts import redirect, render

from .forms import StudentRegistrationForm


def home(request):
    return render(request, "accounts/home.html")


def signup(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":
        form = StudentRegistrationForm(request.POST)

        if form.is_valid():
            user = form.save()
            login(request, user)
            return redirect("dashboard")
    else:
        form = StudentRegistrationForm()

    return render(
        request,
        "accounts/signup.html",
        {"form": form},
    )


def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":
        form = AuthenticationForm(request, data=request.POST)

        if form.is_valid():
            user = form.get_user()
            login(request, user)
            return redirect("dashboard")
    else:
        form = AuthenticationForm()

    return render(
        request,
        "accounts/login.html",
        {"form": form},
    )


@login_required(login_url="/login/")
def dashboard(request):
    from learning.models import Course, Chapter, Question, RATQuestion

    courses = Course.objects.all().order_by("id")
    total_chapters = Chapter.objects.count()
    assessment_categories = [
        {"key": "practice", "title": "Practice Questions", "description": "Self-paced questions with immediate feedback.", "count": Question.objects.filter(category="practice").count()},
        {"key": "cat", "title": "Continuous Assessment Tests (C.A.T)", "description": "Structured continuous assessment question sets.", "count": Question.objects.filter(category="cat").count()},
        {"key": "rat", "title": "Random Assessment Tests (R.A.T)", "description": "Six-hour timed assessments with results after submission.", "count": RATQuestion.objects.filter(document__category="rat", document__status="imported").count()},
    ]

    return render(
        request,
        "accounts/dashboard.html",
        {
            "courses": courses,
            "total_chapters": total_chapters,
            "assessment_categories": assessment_categories,
        },
    )


def logout_view(request):
    logout(request)
    return redirect("home")
