from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('learning', '0004_practiceattempt'),
    ]

    operations = [
        migrations.AddField(
            model_name='question',
            name='category',
            field=models.CharField(
                choices=[
                    ('practice', 'Practice Questions'),
                    ('cat', 'Continuous Assessment Test (C.A.T)'),
                    ('rat', 'Random Assessment Test (R.A.T)'),
                ], db_index=True, default='practice', max_length=12,
            ),
        ),
        migrations.CreateModel(
            name='QuestionDocument',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=200)),
                ('category', models.CharField(choices=[('practice', 'Practice Questions'), ('cat', 'Continuous Assessment Test (C.A.T)'), ('rat', 'Random Assessment Test (R.A.T)')], max_length=12)),
                ('file', models.FileField(upload_to='question_documents/%Y/%m/')),
                ('checksum', models.CharField(blank=True, max_length=64, unique=True)),
                ('status', models.CharField(choices=[('uploaded', 'Uploaded'), ('imported', 'Imported'), ('failed', 'Failed')], default='uploaded', max_length=12)),
                ('imported_count', models.PositiveIntegerField(default=0)),
                ('error_message', models.TextField(blank=True)),
                ('uploaded_at', models.DateTimeField(auto_now_add=True)),
                ('chapter', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='question_documents', to='learning.chapter')),
            ],
            options={'ordering': ['-uploaded_at']},
        ),
    ]
