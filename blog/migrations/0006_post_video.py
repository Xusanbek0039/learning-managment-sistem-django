import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('blog', '0005_post_token'),
    ]

    operations = [
        migrations.AddField(
            model_name='post',
            name='video',
            field=models.FileField(
                blank=True,
                null=True,
                upload_to='posts/videos/',
                validators=[django.core.validators.FileExtensionValidator(['mp4', 'webm', 'mov', 'm4v'])],
                verbose_name='Video',
            ),
        ),
    ]
