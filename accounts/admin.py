from django.contrib import admin
from .models import StudentProfile


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "registration_number",
        "phone",
        "created_at",
    )

    search_fields = (
        "user__username",
        "user__email",
        "registration_number",
    )