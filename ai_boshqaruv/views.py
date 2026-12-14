"""AI Boşqariş — sahifa va JSON API.

Har bir endpoint: login + ``can_use_ai_admin`` (server tomonda), CSRF (Django
middleware), mutatsiyalar faqat POST, rate-limit. API kalit heç qaçon
frontendga çiqmaydi.
"""
import json
import uuid

from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from accounts.security import check_rate_limit, get_client_ip
from ai_yordamchi.jobs import ai_offload

from .agent import AgentError, record_system_note, run_agent
from .generation import openai_client
from .models import AIAdminAction, AIAdminConversation
from .permissions import ai_admin_required
from .services import ActionError, execute_action, reject_action, serialize_action
from .tools import CAPABILITIES, CONFIRM_PHRASE
from .validators import ToolError

MAX_MESSAGE_LEN = 4000

SUGGESTIONS = [
    "Python kursiga yangi test yarat.",
    "Django bölimidagi testlarni körsat.",
    "Video darslarga vaqtli savollar qöş.",
    "5-bölimdagi eski testni öçir.",
    "HTML kursining barça vazifalarini körsat.",
    "Yangi uyga vazifa yarat.",
    "Öquvçilarning test natijalarini tahlil qil.",
]


def _json_body(request):
    try:
        data = json.loads(request.body.decode('utf-8') or '{}')
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _active_conversation(user, create=True):
    conv = AIAdminConversation.objects.filter(user=user, is_archived=False).order_by('-updated_at').first()
    if conv is None and create:
        conv = AIAdminConversation.objects.create(user=user)
    return conv


def _ai_configured():
    try:
        openai_client()
        return True
    except ToolError:
        return False


def _rate_limited(request, action, ip_limit, id_limit, window):
    blocked, msg = check_rate_limit(request, action, identifier=f"u{request.user.pk}",
                                    ip_limit=ip_limit, id_limit=id_limit, window=window)
    return JsonResponse({'error': msg}, status=429) if blocked else None


@ai_admin_required()
@require_GET
def index(request):
    user = request.user
    base = 'accounts/admin/base_admin.html'
    if getattr(user, 'role', '') == 'assistant_admin' and not user.is_superuser:
        base = 'accounts/yordamchi/base_yordamchi.html'
    return render(request, 'ai_boshqaruv/index.html', {
        'base_template': base,
        'capabilities': CAPABILITIES,
        'suggestions': SUGGESTIONS,
        'ai_configured': _ai_configured(),
        'confirm_phrase': CONFIRM_PHRASE,
    })


@ai_admin_required(json_response=True)
@require_GET
def api_conversation(request):
    conv = _active_conversation(request.user, create=False)
    if conv is None:
        return JsonResponse({'conversation_id': None, 'messages': []})
    msgs = []
    rows = conv.messages.filter(role__in=('user', 'assistant')).order_by('-created_at', '-id')[:80]
    ids = set()
    for m in reversed(list(rows)):
        if m.role == 'assistant' and m.tool_data.get('tool_calls') and not m.content:
            continue
        ids.update(m.action_ids or [])
        msgs.append({'role': m.role, 'content': m.content, 'action_ids': m.action_ids or [],
                     'system': m.content.startswith('[TIZIM]')})
    actions = {str(a.pk): serialize_action(a) for a in AIAdminAction.objects.filter(pk__in=ids, user=request.user)}
    return JsonResponse({'conversation_id': conv.pk, 'messages': msgs, 'actions': actions})


@ai_admin_required(json_response=True)
@require_POST
def api_chat(request):
    limited = _rate_limited(request, 'ai_admin_chat', ip_limit=60, id_limit=40, window=600)
    if limited:
        return limited
    data = _json_body(request)
    if data is None:
        return JsonResponse({'error': "Sörov formati notöğri."}, status=400)
    message = data.get('message')
    if not isinstance(message, str) or not message.strip():
        return JsonResponse({'error': "Xabar böş."}, status=400)
    message = message.strip()
    if len(message) > MAX_MESSAGE_LEN:
        return JsonResponse({'error': f"Xabar juda uzun (maks {MAX_MESSAGE_LEN} belgi)."}, status=400)
    if not _ai_configured():
        return JsonResponse({'error': "AI xizmati sozlanmagan: serverda OPENAI_API_KEY topilmadi. "
                                      "Administrator .env faylida kalitni örnatişi kerak."}, status=503)
    request._ai_admin_message = message
    request._ai_admin_ip = get_client_ip(request)
    return _chat_worker(request)


@ai_offload
def _chat_worker(request):
    user = request.user
    conv = _active_conversation(user)
    try:
        out = run_agent(conv, user, request._ai_admin_message, ip=request._ai_admin_ip)
    except AgentError as exc:
        return JsonResponse({'error': str(exc)}, status=502)
    actions = AIAdminAction.objects.filter(pk__in=out['action_ids'], user=user)
    return JsonResponse({
        'conversation_id': conv.pk,
        'reply': out['reply'],
        'action_ids': out['action_ids'],
        'actions': {str(a.pk): serialize_action(a) for a in actions},
    })


@ai_admin_required(json_response=True)
@require_POST
def api_clear(request):
    AIAdminConversation.objects.filter(user=request.user, is_archived=False).update(is_archived=True)
    AIAdminAction.objects.filter(user=request.user, status=AIAdminAction.STATUS_PENDING).update(
        status=AIAdminAction.STATUS_EXPIRED)
    conv = AIAdminConversation.objects.create(user=request.user)
    return JsonResponse({'ok': True, 'conversation_id': conv.pk})


def _action_id(data):
    raw = data.get('action_id') if data else None
    try:
        return uuid.UUID(str(raw))
    except (ValueError, TypeError):
        return None


@ai_admin_required(json_response=True)
@require_POST
def api_action_confirm(request):
    limited = _rate_limited(request, 'ai_admin_exec', ip_limit=60, id_limit=40, window=600)
    if limited:
        return limited
    data = _json_body(request)
    action_id = _action_id(data)
    if action_id is None:
        return JsonResponse({'error': "Amal ID notöğri."}, status=400)
    token = data.get('token') if isinstance(data.get('token'), str) else ''
    confirm_text = data.get('confirm_text') if isinstance(data.get('confirm_text'), str) else ''
    try:
        action = execute_action(action_id, request.user, token, confirm_text[:50])
    except ActionError as exc:
        return JsonResponse({'error': str(exc)}, status=exc.status)

    if action.status == AIAdminAction.STATUS_SUCCESS:
        note = f"Admin tasdiqladi va amal MUVAFFAQIYATLI bajarildi: {action.description}. " \
               f"Natija: {(action.result or {}).get('message', '')} (action_id={action.pk})"
    else:
        note = f"Admin tasdiqladi, lekin amal BAJARILMADI (xatolik, özgarişlar bekor qilindi): " \
               f"{action.description}. Xato: {action.error} (action_id={action.pk})"
    record_system_note(action.conversation, note)
    return JsonResponse({'ok': action.status == AIAdminAction.STATUS_SUCCESS,
                         'action': serialize_action(action)},
                        status=200 if action.status == AIAdminAction.STATUS_SUCCESS else 422)


@ai_admin_required(json_response=True)
@require_POST
def api_action_reject(request):
    data = _json_body(request)
    action_id = _action_id(data)
    if action_id is None:
        return JsonResponse({'error': "Amal ID notöğri."}, status=400)
    try:
        action = reject_action(action_id, request.user)
    except ActionError as exc:
        return JsonResponse({'error': str(exc)}, status=exc.status)
    record_system_note(action.conversation, f"Admin taklifni BEKOR QILDI: {action.description} (action_id={action.pk})")
    return JsonResponse({'ok': True, 'action': serialize_action(action)})


@ai_admin_required(json_response=True)
@require_GET
def api_actions(request):
    """Amallar tarixi. Superuser/asosiy admin hammaning yozuvini, yordamçi admin faqat özinikini köradi."""
    user = request.user
    qs = AIAdminAction.objects.select_related('user').exclude(operation_type='read')
    if not (user.is_superuser or getattr(user, 'role', '') == 'admin'):
        qs = qs.filter(user=user)
    status = request.GET.get('status')
    if status in dict(AIAdminAction.STATUS_CHOICES):
        qs = qs.filter(status=status)
    page = Paginator(qs.order_by('-created_at'), 15).get_page(request.GET.get('page'))
    return JsonResponse({
        'results': [serialize_action(a, with_preview=False) for a in page],
        'page': page.number, 'pages': page.paginator.num_pages, 'total': page.paginator.count,
    })
