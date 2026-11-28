import re

from django import forms

from .models import POST_MAX_IMAGES, Post, PostComment, PostImage

VIDEO_MAX_BYTES = 10 * 1024 * 1024  # 10 MB


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.ImageField):
    def clean(self, data, initial=None):
        if isinstance(data, (list, tuple)):
            return [super(MultipleImageField, self).clean(d, initial) for d in data if d]
        return [super().clean(data, initial)] if data else []


class PostForm(forms.ModelForm):
    title = forms.CharField(
        max_length=300,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Post sarlavhasi'})
    )
    content = forms.CharField(
        widget=forms.Textarea(attrs={'class': 'form-control', 'placeholder': 'Post matni...', 'rows': 6})
    )
    images = MultipleImageField(
        required=False,
        widget=MultipleFileInput(attrs={'class': 'form-control', 'accept': 'image/*'})
    )
    video = forms.FileField(
        required=False,
        widget=forms.ClearableFileInput(attrs={
            'class': 'form-control',
            'accept': 'video/mp4,video/webm,video/quicktime,.mp4,.webm,.mov,.m4v',
        })
    )
    post_type = forms.ChoiceField(
        choices=Post.POST_TYPES,
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    is_published = forms.BooleanField(
        required=False,
        initial=True,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'})
    )

    class Meta:
        model = Post
        fields = ['title', 'content', 'video', 'post_type', 'is_published']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.remove_image_ids = set()
        if self.is_bound:
            for raw in self.data.getlist('remove_images') if hasattr(self.data, 'getlist') else []:
                if raw == 'cover' or raw.isdigit():
                    self.remove_image_ids.add(raw)

    def _existing_image_count(self):
        post = self.instance
        if not post.pk:
            return 0
        count = 1 if post.image and 'cover' not in self.remove_image_ids else 0
        count += post.gallery.exclude(pk__in=[int(i) for i in self.remove_image_ids if i.isdigit()]).count()
        return count

    def clean_images(self):
        images = self.cleaned_data.get('images') or []
        total = self._existing_image_count() + len(images)
        if total > POST_MAX_IMAGES:
            raise forms.ValidationError(
                f"Eng köpi bilan {POST_MAX_IMAGES} ta rasm yuklaş mumkin "
                f"(jami {total} ta böldi)."
            )
        return images

    def save(self, commit=True):
        """Saves the post, then syncs cover + gallery images. Requires commit=True
        or a later call to save_images() after the post has a pk."""
        post = super().save(commit=commit)
        if commit:
            self.save_images()
        return post

    def save_images(self):
        post = self.instance
        new_images = list(self.cleaned_data.get('images') or [])

        gallery_remove = [int(i) for i in self.remove_image_ids if i.isdigit()]
        if gallery_remove:
            for item in post.gallery.filter(pk__in=gallery_remove):
                item.image.delete(save=False)
                item.delete()

        if 'cover' in self.remove_image_ids and post.image:
            post.image.delete(save=False)
            post.image = None

        # Fill missing cover: promote first gallery image, else first new upload
        if not post.image:
            first = post.gallery.first()
            if first:
                post.image = first.image.name
                first.delete()  # keep the file, it now belongs to the cover
            elif new_images:
                post.image = new_images.pop(0)
            post.save(update_fields=['image'])

        start = (post.gallery.order_by('-order').values_list('order', flat=True).first() or 0) + 1
        for offset, img in enumerate(new_images):
            PostImage.objects.create(post=post, image=img, order=start + offset)

    def clean_video(self):
        video = self.cleaned_data.get('video')
        # Only validate newly uploaded files (existing FieldFile / cleared = False pass through)
        if video and hasattr(video, 'content_type'):
            if video.size > VIDEO_MAX_BYTES:
                raise forms.ValidationError(
                    f"Video hajmi {VIDEO_MAX_BYTES // (1024 * 1024)} MB dan oşmasligi kerak "
                    f"(yuklangan: {video.size / (1024 * 1024):.1f} MB)."
                )
            if video.content_type and not (
                video.content_type.startswith('video/') or video.content_type == 'application/octet-stream'
            ):
                raise forms.ValidationError("Faqat video fayl yuklang (mp4, webm, mov).")
        return video


class CommentForm(forms.ModelForm):
    content = forms.CharField(
        max_length=1000,
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'placeholder': 'Izoh yozing...',
            'rows': 3,
            'maxlength': 1000,
        })
    )

    class Meta:
        model = PostComment
        fields = ['content']

    def clean_content(self):
        content = ' '.join(self.cleaned_data['content'].split())
        words = re.findall(r"[^\W\d_]+(?:['ʻ’][^\W\d_]+)*", content, re.UNICODE)
        letters = ''.join(char for word in words for char in word if char.isalpha()).lower()
        vowels = set('aeiouаеёиоуыэюя')

        meaningful_words = 0
        for word in words:
            normalized_word = word.lower()
            has_vowel = any(char in vowels for char in normalized_word)
            has_consonant = any(char.isalpha() and char not in vowels for char in normalized_word)
            if len(normalized_word.replace("'", '').replace('ʻ', '').replace('’', '')) >= 3 and has_vowel and has_consonant:
                meaningful_words += 1

        if len(letters) < 10 or len(words) < 2 or meaningful_words < 2:
            raise forms.ValidationError(
                "Iltimos, kamida ikki tuşunarli sözdan iborat mazmunli izoh yozing."
            )

        if len(set(letters)) < 4 or re.search(r'(.)\1{3,}', letters):
            raise forms.ValidationError(
                "Izohda takroriy yoki tasodifiy belgilar köp. Fikringizni tuşunarli yozing."
            )

        return content
