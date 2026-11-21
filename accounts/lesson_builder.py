"""Kurs kontentini tez qöşiş: ketma-ket oqim, bir neçta video, savollar, ötkaziş.

Öqituvçi kursni tözirganda odatda bir xil zanjirni takrorlaydi:
bölim → video → uyga vazifa → test → keyingi bölim. Bu modul şu zanjirni
qisqartiradi:

* ``flow_redirect`` / ``flow_prompt`` — har saqlaşdan söng keyingi qadamni
  söraydi ("Şu bölimga video qöşasizmi?") va formani tayyor oçib beradi;
* ``bulk_add_videos`` — bir neçta video darsni bitta formada qöşiş;
* ``parse_inline_questions`` / ``attach_inline_questions`` — test savollarini
  alohida panelga ötmasdan, dars qöşiş sahifasining özida kiritiş;
* ``move_lessons`` — adaşib bölimsiz (yoki boşqa bölimga) qöşilgan darslarni
  kerakli bölimga ötkaziş.
"""
import json
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest
from urllib.parse import urlencode, urlparse

import requests
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import transaction
from django.db.models import Max, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import Lesson, Profession, Section, VideoLesson

# Oqim tartibi: saqlangan narsa → keyingi taklif qilinadigan dars turi.
FLOW_NEXT = {
    'section': 'video',
    'video': 'homework',
    'homework': 'test',
    'test': 'video',       # test'dan söng: yangi bölim (asosiy taklif) yoki yana video
    'speaking': 'video',
}
FLOW_STEPS = (('section', 'Bölim'), ('video', 'Video'), ('homework', 'Vazifa'), ('test', 'Test'))
TYPE_NAMES = {
    'video': 'video dars',
    'homework': 'uyga vazifa',
    'test': 'test',
    'dictionary': 'luğat',
    'speaking': 'speaking vazifa',
}
TYPE_ICONS = {
    'video': 'bi-play-circle-fill',
    'homework': 'bi-file-earmark-text-fill',
    'test': 'bi-patch-question-fill',
}

MAX_BULK_VIDEOS = 50
MAX_INLINE_QUESTIONS = 300
URL_MAX_LENGTH = 200   # VideoLesson.video_url / youtube_url — URLField (200)

_UA = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36'
)


# ── Umumiy yordamçilar ───────────────────────────────────────────────────────

def staff_profession(request, pk):
    """(profession, None) yoki (None, redirect). Admin — hamma kurs, ustoz — özinikilar."""
    user = request.user
    if not (user.is_admin or user.is_teacher):
        return None, redirect('home')
    profession = get_object_or_404(Profession, pk=pk)
    if user.is_teacher and not user.is_admin and not user.teaching_professions.filter(pk=profession.pk).exists():
        messages.error(request, "Sizda bu kursga kiriş huquqi yöq!")
        return None, redirect('professions')
    return profession, None


def next_lesson_order(profession, section):
    """Bölim (yoki bölimsiz qism) oxiriga qöyiş uçun tartib raqami."""
    current = (
        Lesson.objects.filter(profession=profession, section=section)
        .aggregate(m=Max('order'))['m']
    )
    return (current or 0) + 1


def video_url_kind(url):
    """'youtube' / 'vimeo' yoki None (havola yaroqsiz bölsa)."""
    url = (url or '').strip()
    if not url or len(url) > URL_MAX_LENGTH:
        return None
    try:
        URLValidator(schemes=['http', 'https'])(url)
    except ValidationError:
        return None
    host = (urlparse(url).hostname or '').lower()
    if host == 'vimeo.com' or host.endswith('.vimeo.com'):
        return 'vimeo'
    if host in ('youtu.be', 'youtube.com') or host.endswith('.youtube.com'):
        return 'youtube'
    return None


def _generate_articles(lesson_pks):
    from .views import _generate_ai_article
    for pk in lesson_pks:
        lesson = Lesson.objects.select_related('profession').filter(pk=pk).first()
        if lesson is None or lesson.ai_article:
            continue
        article = _generate_ai_article(lesson.title, lesson.profession.name)
        if article:
            Lesson.objects.filter(pk=pk).filter(Q(ai_article__isnull=True) | Q(ai_article='')).update(
                ai_article=article,
            )


def generate_articles_in_background(lesson_pks):
    """Video darslar uçun AI maqolani fonda yaratadi.

    Ilgari maqola saqlaş sörovi içida (sinxron) yaratilardi — har bir video
    10-60 soniya kuttirardi. Bir nechta video bitta fon vazifasida ketma-ket
    işlanadi, umumiy AI navbatini band qilib qöymaydi.
    """
    lesson_pks = [pk for pk in lesson_pks if pk]
    if not lesson_pks:
        return
    from ai_yordamchi import jobs as ai_jobs
    ai_jobs.submit(_generate_articles, lesson_pks)


# ── Ketma-ket qöşiş oqimi ────────────────────────────────────────────────────

def flow_redirect(request, profession, section, done, saved=None, count=None):
    """Saqlangandan söng keyingi qadamni söraydigan dars qöşiş sahifasiga yöllaydi."""
    if profession.is_lesson_limit_reached:
        messages.success(request, "Saqlandi! Mavzu (dars) limiti töldi — yangi dars qöşib bölmaydi.")
        return redirect('manage_lessons', pk=profession.pk)
    params = {'type': FLOW_NEXT.get(done, 'video'), 'flow': done}
    if section is not None:
        params['section'] = section.pk
    if saved:
        params['saved'] = saved
    if count:
        params['n'] = count
    return redirect(f"{reverse('add_lesson', args=[profession.pk])}?{urlencode(params)}")


def _add_url(profession, lesson_type, section):
    params = {'type': lesson_type}
    if section is not None:
        params['section'] = section.pk
    return f"{reverse('add_lesson', args=[profession.pk])}?{urlencode(params)}"


def _bulk_url(profession, section):
    url = reverse('bulk_add_videos', args=[profession.pk])
    return f"{url}?{urlencode({'section': section.pk})}" if section is not None else url


def flow_prompt(request, profession, section, lesson_type):
    """Dars qöşiş sahifasi tepasidagi "keyingi qadam" oynasi uçun ma'lumot."""
    done = request.GET.get('flow')
    if done not in FLOW_NEXT:
        return None
    if done == 'section' and section is None:
        return None

    saved = None
    saved_pk = request.GET.get('saved')
    if saved_pk and str(saved_pk).isdigit():
        saved = Lesson.objects.filter(pk=int(saved_pk), profession=profession).first()
    try:
        count = int(request.GET.get('n') or 0)
    except (TypeError, ValueError):
        count = 0

    if done == 'section':
        headline = f"«{section.title}» bölimi yaratildi"
    elif done == 'video' and count > 1:
        headline = f"{count} ta video dars saqlandi"
    elif saved is not None:
        headline = f"{TYPE_NAMES.get(saved.lesson_type, 'Dars').capitalize()} saqlandi: «{saved.title}»"
        if saved.lesson_type == 'test':
            quiz = getattr(saved, 'quiz', None)
            n_questions = quiz.quiz_questions.count() if quiz is not None else 0
            headline += f" — {n_questions} ta savol" if n_questions else " — savolsiz (qoralama)"
    else:
        headline = "Saqlandi"

    finish_href = reverse('manage_lessons', args=[profession.pk])
    new_section_href = reverse('add_section', args=[profession.pk])
    where = "Şu bölimga" if section is not None else "Endi"
    alts = []

    if done == 'test':
        question = "Bu bölim tayyor! Keyingi bölimni qöşasizmi?"
        yes_label, yes_href = "Ha, yangi bölim qöşaman", new_section_href
        alts.append({'label': "Şu bölimga yana video", 'icon': 'bi-play-circle-fill', 'href': ''})
        for t in ('homework', 'test'):
            alts.append({'label': f"Şu bölimga yana {TYPE_NAMES[t]}", 'icon': TYPE_ICONS[t],
                         'href': _add_url(profession, t, section)})
    else:
        type_name = TYPE_NAMES.get(lesson_type, 'dars')
        question = f"{where} {type_name} qöşasizmi?"
        yes_label, yes_href = f"Ha, {type_name} qöşaman", ''
        if lesson_type == 'video':
            alts.append({'label': "Bir neçta videoni birdan qöşiş", 'icon': 'bi-collection-play-fill',
                         'href': _bulk_url(profession, section)})
        for t in ('video', 'homework', 'test'):
            if t != lesson_type:
                alts.append({'label': f"Uning örniga {TYPE_NAMES[t]}", 'icon': TYPE_ICONS[t],
                             'href': _add_url(profession, t, section)})
        if done != 'section':
            alts.append({'label': "Yangi bölim qöşiş", 'icon': 'bi-folder-plus', 'href': new_section_href})

    done_idx = [k for k, _ in FLOW_STEPS].index(done) if done in dict(FLOW_STEPS) else -1
    steps = []
    for idx, (key, label) in enumerate(FLOW_STEPS):
        if idx <= done_idx:
            state = 'done'
        elif key == lesson_type:
            state = 'current'
        else:
            state = 'todo'
        steps.append({'key': key, 'label': label, 'state': state})

    return {
        'done': done,
        'headline': headline,
        'question': question,
        'yes_label': yes_label,
        'yes_href': yes_href,
        'alts': alts,
        'finish_href': finish_href,
        'steps': steps,
        'section_title': section.title if section is not None else '',
    }


# ── Test savollarini sahifaning özida kiritiş ───────────────────────────────

def load_questions_payload(raw):
    """Formadagi ``questions_json`` ni röyxatga aylantiradi (xato bölsa — böş röyxat)."""
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return data if isinstance(data, list) else []


def parse_inline_questions(raw):
    """``questions_json`` → (toza savollar, xatolar).

    Böş kartalar (na matn, na variant) e'tiborsiz qoldiriladi. Bittadan
    ortiq töğri variant belgilansa savol avtomatik "köp tanlovli" böladi.
    Tekşiruv qoidalari import/AI bilan bir xil (``quiz.importers._validate_row``).
    """
    from quiz.importers import _validate_row

    if raw:
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return [], ["Savollarni öqib bölmadi. Sahifani yangilab, qayta urinib köring."]
        if not isinstance(data, list):
            return [], ["Savollar notöğri formatda yuborildi."]
    else:
        data = []
    if len(data) > MAX_INLINE_QUESTIONS:
        return [], [f"Bir martada köpi bilan {MAX_INLINE_QUESTIONS} ta savol qöşiş mumkin."]

    cleaned, errors = [], []
    for idx, item in enumerate(data, 1):
        if not isinstance(item, dict):
            errors.append(f"{idx}-savol: notöğri format.")
            continue
        text = str(item.get('text') or '').strip()
        options = []
        for opt in item.get('options') or []:
            if not isinstance(opt, dict):
                continue
            opt_text = str(opt.get('text') or '').strip()
            if opt_text:
                options.append({'text': opt_text[:2000], 'is_correct': bool(opt.get('is_correct'))})
        if not text and not options:
            continue
        n_correct = sum(1 for o in options if o['is_correct'])
        row = {
            'text': text,
            'type': 'multiple_choice' if n_correct > 1 else 'single_choice',
            'options': options,
            'explanation': str(item.get('explanation') or '').strip(),
        }
        row_errors = _validate_row(row)
        if row_errors:
            errors.append(f"{idx}-savol: " + ' '.join(row_errors))
            continue
        cleaned.append(row)
    return cleaned, errors


def attach_inline_questions(quiz, rows, user):
    """Toza savollarni savollar bankiga yozib, quizga biriktiradi (tranzaksiya içida çaqiring)."""
    from quiz.models import AnswerOption, Question, QuestionStatus, QuizQuestion

    now = timezone.now()
    start = quiz.quiz_questions.count()
    for offset, row in enumerate(rows):
        question = Question.objects.create(
            text=row['text'],
            type=row['type'],
            explanation=row['explanation'],
            status=QuestionStatus.PUBLISHED,
            created_by=user,
            usage_count=1,
            last_used_at=now,
        )
        AnswerOption.objects.bulk_create([
            AnswerOption(question=question, text=o['text'], is_correct=o['is_correct'], order=i)
            for i, o in enumerate(row['options'])
        ])
        QuizQuestion.objects.create(quiz=quiz, question=question, order=start + offset)
    return len(rows)


# ── Darslarni boşqa bölimga ötkaziş ─────────────────────────────────────────

@login_required
@require_POST
def move_lessons(request, pk):
    profession, denied = staff_profession(request, pk)
    if denied:
        return denied
    manage_url = reverse('manage_lessons', args=[profession.pk])

    ids = sorted({int(x) for x in request.POST.getlist('lesson_ids') if str(x).isdigit()})
    if not ids:
        messages.error(request, "Ötkaziş uçun kamida bitta dars tanlang.")
        return redirect(manage_url)

    target = (request.POST.get('target_section') or '').strip()
    section = None
    if target not in ('', 'none'):
        if not target.isdigit():
            messages.error(request, "Bölim notöğri tanlandi.")
            return redirect(manage_url)
        section = get_object_or_404(Section, pk=int(target), profession=profession)

    lessons = list(
        profession.lessons.filter(pk__in=ids)
        .order_by('section__order', 'section_id', 'order', 'created_at')
    )
    target_id = section.pk if section is not None else None
    moving = [lesson for lesson in lessons if lesson.section_id != target_id]
    if moving:
        with transaction.atomic():
            start = next_lesson_order(profession, section)
            for offset, lesson in enumerate(moving):
                lesson.section = section
                lesson.order = start + offset
            Lesson.objects.bulk_update(moving, ['section', 'order'])

    target_name = section.title if section is not None else "Bölimsiz darslar"
    if moving:
        messages.success(request, f"{len(moving)} ta dars «{target_name}» ga ötkazildi.")
    else:
        messages.info(request, f"Tanlangan darslar allaqaçon «{target_name}» da.")
    anchor = f"#section-{section.pk}" if section is not None else "#nosection"
    return redirect(manage_url + anchor)


# ── Bir nechta video darsni birdan qöşiş ────────────────────────────────────

@login_required
def bulk_add_videos(request, pk):
    profession, denied = staff_profession(request, pk)
    if denied:
        return denied

    sections = profession.sections.filter(is_active=True)
    section_id = request.POST.get('section') if request.method == 'POST' else request.GET.get('section')
    section = None
    if section_id and str(section_id).isdigit():
        section = get_object_or_404(Section, pk=section_id, profession=profession)

    remaining = None
    if profession.topic_count:
        remaining = max(0, profession.topic_count - profession.lessons.count())
        if remaining == 0:
            messages.error(
                request,
                f"Mavzu (dars) limiti töldi: {profession.topic_count} ta. Limitni oşiriş uçun kursni tahrirlang.",
            )
            return redirect('manage_lessons', pk=profession.pk)

    rows, errors = [], []
    if request.method == 'POST':
        titles = request.POST.getlist('title')
        urls = request.POST.getlist('url')
        for num, (title, url) in enumerate(zip_longest(titles, urls, fillvalue=''), 1):
            title, url = title.strip(), url.strip()
            if not title and not url:
                continue
            rows.append({'title': title, 'url': url})
            if not title:
                errors.append(f"{num}-qator: dars nomini kiriting.")
            elif len(title) > 300:
                errors.append(f"{num}-qator: dars nomi juda uzun (300 belgidan oşmasin).")
            if not url:
                errors.append(f"{num}-qator: video havolasini kiriting.")
            elif not video_url_kind(url):
                errors.append(f"{num}-qator: havola YouTube yoki Vimeo havolasi bölişi kerak.")
        if not rows:
            errors.append("Kamida bitta video kiriting.")
        elif len(rows) > MAX_BULK_VIDEOS:
            errors.append(f"Bir martada köpi bilan {MAX_BULK_VIDEOS} ta video qöşiş mumkin.")
        elif remaining is not None and len(rows) > remaining:
            errors.append(
                f"Mavzu limiti: yana faqat {remaining} ta dars qöşiş mumkin, siz {len(rows)} ta kiritdingiz."
            )

        if not errors:
            created = []
            with transaction.atomic():
                start = next_lesson_order(profession, section)
                for offset, row in enumerate(rows):
                    kind = video_url_kind(row['url'])
                    lesson = Lesson.objects.create(
                        profession=profession,
                        section=section,
                        title=row['title'],
                        lesson_type='video',
                        order=start + offset,
                        created_by=request.user,
                    )
                    VideoLesson.objects.create(
                        lesson=lesson,
                        video_url=row['url'] if kind == 'vimeo' else None,
                        youtube_url=row['url'] if kind == 'youtube' else None,
                        duration=0,   # server YouTube/Vimeo'dan özi aniqlaydi
                    )
                    created.append(lesson)

            generate_articles_in_background([lesson.pk for lesson in created])

            from .views import send_course_notification
            listing = '\n'.join(f"📚 {lesson.title}" for lesson in created[:15])
            if len(created) > 15:
                listing += f"\n… va yana {len(created) - 15} ta"
            send_course_notification(
                profession=profession,
                title=f"🎬 {len(created)} ta yangi video dars" if len(created) > 1 else f"🎬 Yangi video dars: {created[0].title}",
                content=f"'{profession.name}' kursiga yangi video darslar qöşildi:\n\n{listing}\n\nDarslarni köriş uçun kursga kiring!",
                sender=request.user,
            )
            return flow_redirect(
                request, profession, section, 'video',
                saved=created[0].pk if len(created) == 1 else None,
                count=len(created),
            )

    if not rows:
        rows = [{'title': '', 'url': ''} for _ in range(3)]

    return render(request, 'accounts/manage/bulk_add_videos.html', {
        'profession': profession,
        'sections': sections,
        'section': section,
        'rows': rows,
        'errors': errors,
        'remaining': remaining,
        'max_rows': MAX_BULK_VIDEOS if remaining is None else min(MAX_BULK_VIDEOS, remaining),
    })


def _fetch_video_title(url):
    kind = video_url_kind(url)
    if kind is None:
        return url, ''
    endpoint = 'https://www.youtube.com/oembed' if kind == 'youtube' else 'https://vimeo.com/api/oembed.json'
    try:
        response = requests.get(endpoint, params={'url': url, 'format': 'json'},
                                headers={'User-Agent': _UA}, timeout=6)
        if response.ok:
            return url, str(response.json().get('title') or '').strip()[:300]
    except (requests.RequestException, ValueError):
        pass
    return url, ''


@login_required
@require_POST
def video_titles_lookup(request):
    """YouTube/Vimeo havolalaridan video nomlarini oladi (oEmbed). Faqat şu ikki xizmatga sörov ketadi."""
    if not (request.user.is_admin or request.user.is_teacher):
        return JsonResponse({'error': 'Ruxsat yöq'}, status=403)
    try:
        data = json.loads(request.body or b'{}')
    except ValueError:
        data = {}
    raw_urls = data.get('urls') if isinstance(data, dict) else None
    if not isinstance(raw_urls, list):
        return JsonResponse({'titles': {}})
    urls = []
    for url in raw_urls:
        url = str(url or '').strip()
        if url and url not in urls and video_url_kind(url):
            urls.append(url)
    urls = urls[:MAX_BULK_VIDEOS]
    if not urls:
        return JsonResponse({'titles': {}})
    with ThreadPoolExecutor(max_workers=min(6, len(urls))) as pool:
        titles = dict(pool.map(_fetch_video_title, urls))
    return JsonResponse({'titles': {u: t for u, t in titles.items() if t}})
