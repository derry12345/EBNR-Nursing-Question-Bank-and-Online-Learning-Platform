from django.contrib import admin
from django import forms
from django.contrib import messages
from .models import Course, Chapter, Lesson, Question, Answer, QuestionDocument


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ('name', 'created_at')
    search_fields = ('name',)


@admin.register(Chapter)
class ChapterAdmin(admin.ModelAdmin):
    list_display = ('title', 'course', 'order', 'cat_duration_minutes')
    list_filter = ('course',)
    search_fields = ('title',)
    ordering = ('course', 'order')


@admin.register(Lesson)
class LessonAdmin(admin.ModelAdmin):
    list_display = ('title', 'chapter', 'order')
    list_filter = ('chapter',)
    search_fields = ('title',)
    ordering = ('chapter', 'order')


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = (
        'question_text',
        'chapter',
        'difficulty',
        'category',
        'source_document',
        'source_page',
        'created_at',
    )
    list_filter = ('category', 'difficulty', 'chapter')
    search_fields = ('question_text', 'source_document')
    ordering = ('chapter', 'difficulty')


@admin.register(Answer)
class AnswerAdmin(admin.ModelAdmin):
    list_display = (
        'answer_text',
        'question',
        'is_correct',
    )
    list_filter = ('is_correct',)
    search_fields = ('answer_text',)

class QuestionDocumentForm(forms.ModelForm):
    class Meta:
        model = QuestionDocument
        fields = '__all__'

    def clean(self):
        cleaned = super().clean()
        uploaded = cleaned.get('file')
        if uploaded and not getattr(uploaded, '_committed', False):
            if not uploaded.name.lower().endswith(('.pdf', '.docx')):
                self.add_error('file', 'Only PDF and DOCX files are supported.')
            else:
                from .importing import file_sha256
                checksum = file_sha256(uploaded)
                if QuestionDocument.objects.filter(checksum=checksum).exists():
                    self.add_error('file', 'This exact document has already been uploaded. Duplicate import blocked.')
                cleaned['checksum'] = checksum
        return cleaned


@admin.register(QuestionDocument)
class QuestionDocumentAdmin(admin.ModelAdmin):
    form = QuestionDocumentForm
    list_display = ('title', 'chapter', 'category', 'status', 'imported_count', 'uploaded_at')
    list_filter = ('category', 'status', 'chapter__course')
    search_fields = ('title', 'file', 'chapter__title')
    readonly_fields = ('checksum', 'status', 'imported_count', 'error_message', 'uploaded_at')
    fields = ('title', 'chapter', 'category', 'file', 'checksum', 'status', 'imported_count', 'error_message', 'uploaded_at')

    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))
        if obj is not None:
            fields.append('file')
        return fields

    def save_model(self, request, obj, form, change):
        if change:
            super().save_model(request, obj, form, change)
            return
        from .importing import import_question_document
        obj.checksum = form.cleaned_data.get('checksum', '')
        super().save_model(request, obj, form, change)
        try:
            obj.imported_count = import_question_document(obj)
            obj.status = 'imported'
            obj.error_message = ''
        except Exception as exc:
            obj.status = 'failed'
            obj.error_message = str(exc)[:4000]
        obj.save(update_fields=['imported_count', 'status', 'error_message'])
        if obj.status == 'imported':
            self.message_user(request, f'{obj.imported_count} questions imported into {obj.get_category_display()}.', messages.SUCCESS)
        else:
            self.message_user(request, f'Import failed: {obj.error_message}', messages.ERROR)
