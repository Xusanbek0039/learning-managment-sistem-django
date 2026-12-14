"""Tool'larni bajariş, takliflarni saqlaş va tasdiqlangan amallarni ijro etiş.

Bu modul AI va DB orasidagi yagona darvoza:
  * ``dispatch_tool`` — AI çaqirgan tool'ni tekşirib bajaradi. Öqiş tool'lari
    darhol, yoziş tool'lari esa FAQAT ``pending`` taklif yaratadi.
  * ``execute_action`` — admin tasdiqlagandan söng saqlangan payload'ni
    tranzaksiya içida bajaradi. Xatoda heç qanday qisman özgariş qolmaydi.
"""
from __future__ import annotations

import json
import logging

from django.db import transaction
from django.utils import timezone

from .models import AIAdminAction, payload_digest
from .tools import CONFIRM_PHRASE, REGISTRY, ToolContext
from .validators import ToolError

logger = logging.getLogger(__name__)

MAX_RESULT_CHARS = 12000


class ActionError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _truncate_json(data):
    text = json.dumps(data, ensure_ascii=False, default=str)
    if len(text) > MAX_RESULT_CHARS:
        return json.dumps({'truncated': True, 'partial': text[:MAX_RESULT_CHARS]}, ensure_ascii=False)
    return text


def _short(data, limit=2000):
    text = json.dumps(data, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[:limit] + '…'


def dispatch_tool(ctx: ToolContext, name: str, raw_arguments) -> tuple[str, list]:
    """Tool'ni bajaradi. (AI uçun JSON matn, yaratilgan pending action id lari) qaytaradi."""
    tool = REGISTRY.get(name)
    if tool is None:
        return json.dumps({'error': f"'{name}' degan tool yöq."}, ensure_ascii=False), []

    if isinstance(raw_arguments, str):
        try:
            args = json.loads(raw_arguments or '{}')
        except json.JSONDecodeError:
            return json.dumps({'error': "Argumentlar yaroqli JSON emas."}, ensure_ascii=False), []
    else:
        args = raw_arguments or {}
    if not isinstance(args, dict):
        return json.dumps({'error': "Argumentlar obyekt bölişi kerak."}, ensure_ascii=False), []

    allowed = set(tool.parameters.get('properties', {}).keys())
    unknown = set(args) - allowed
    if unknown:
        return json.dumps({'error': f"Noma'lum argument(lar): {', '.join(sorted(unknown))}"}, ensure_ascii=False), []

    interpretation = str(args.pop('interpretation', '') or '')[:1000]

    if not tool.is_write:
        status, error, result = AIAdminAction.STATUS_SUCCESS, '', None
        try:
            result = tool.run(ctx, args)
        except ToolError as exc:
            status, error = AIAdminAction.STATUS_FAILED, str(exc)
        except Exception:
            logger.exception('AI admin read tool xatosi: %s', name)
            status, error = AIAdminAction.STATUS_FAILED, "Içki xatolik."
        AIAdminAction.objects.create(
            user=ctx.user, conversation=ctx.conversation, instruction=ctx.instruction[:4000],
            interpretation=interpretation, tool_name=name, operation_type='read',
            description=f"Öqiş: {name}", payload=args, payload_hash=payload_digest(args),
            status=status, error=error, ip_address=ctx.ip,
            result={'summary': _short(result, 1500)} if result is not None else {},
            decided_at=timezone.now(), executed_at=timezone.now(),
        )
        if error:
            return json.dumps({'error': error}, ensure_ascii=False), []
        return _truncate_json(result), []

    # ── Yoziş: faqat taklif ──
    try:
        proposal = tool.prepare(ctx, args)
    except ToolError as exc:
        return json.dumps({'error': str(exc), 'note': "Heç narsa saqlanmadi."}, ensure_ascii=False), []
    except Exception:
        logger.exception('AI admin propose xatosi: %s', name)
        return json.dumps({'error': "Taklifni tayyorlaşda içki xatolik. Heç narsa saqlanmadi."}, ensure_ascii=False), []

    preview = dict(proposal.preview)
    preview.setdefault('confirm_label', "Tasdiqlaş va öçiriş" if tool.op == 'delete' else "Tasdiqlaş va bajariş")
    preview['danger'] = bool(preview.get('danger') or tool.op == 'delete')
    if proposal.typed_confirmation:
        preview['confirm_phrase'] = CONFIRM_PHRASE

    action = AIAdminAction.objects.create(
        user=ctx.user, conversation=ctx.conversation, instruction=ctx.instruction[:4000],
        interpretation=interpretation, tool_name=name, operation_type=tool.op,
        description=proposal.description[:500], target_label=proposal.target_label[:500],
        target=proposal.target, payload=proposal.payload, payload_hash=payload_digest(proposal.payload),
        preview=preview, requires_typed_confirmation=proposal.typed_confirmation,
        status=AIAdminAction.STATUS_PENDING, ip_address=ctx.ip,
    )
    return json.dumps({
        'status': 'pending_admin_approval',
        'action_id': str(action.pk),
        'summary': proposal.description,
        'items_in_preview': len(preview.get('items') or []),
        'note': "Preview adminga körsatildi. Amal HALI BAJARILMAGAN — admin 'Tasdiqlaş' tugmasini "
                "bosmaguncha bajarildi deb aytma.",
    }, ensure_ascii=False), [str(action.pk)]


def serialize_action(action: AIAdminAction, *, with_preview=True):
    data = {
        'id': str(action.pk),
        'tool': action.tool_name,
        'operation': action.operation_type,
        'operation_label': action.get_operation_type_display(),
        'description': action.description,
        'target': action.target_label,
        'status': 'expired' if action.is_expired else action.status,
        'status_label': "Muddati ötdi" if action.is_expired else action.get_status_display(),
        'admin': action.user.get_full_name() or action.user.username if action.user else '—',
        'created_at': timezone.localtime(action.created_at).strftime('%Y-%m-%d %H:%M'),
        'executed_at': timezone.localtime(action.executed_at).strftime('%Y-%m-%d %H:%M') if action.executed_at else None,
        'error': action.error,
        'result_message': (action.result or {}).get('message', ''),
    }
    if with_preview and action.operation_type != 'read':
        data['preview'] = action.preview
        if action.status == AIAdminAction.STATUS_PENDING and not action.is_expired:
            data['token'] = action.approval_token()
    return data


def execute_action(action_id, user, token, confirm_text=''):
    """Tasdiqlangan amalni bajaradi. Muvaffaqiyatsizlikda DB özgarişlari qaytariladi."""
    with transaction.atomic():
        action = (AIAdminAction.objects.select_for_update()
                  .filter(pk=action_id, user=user).first())
        if action is None:
            raise ActionError("Amal topilmadi.", status=404)
        if action.status != AIAdminAction.STATUS_PENDING:
            raise ActionError("Bu amal allaqaçon körib çiqilgan.", status=409)
        expired = action.is_expired
        if expired:
            # Tranzaksiya içida raise qilinsa holat qaytarilib ketadi — avval saqlab, keyin xato.
            action.status = AIAdminAction.STATUS_EXPIRED
            action.decided_at = timezone.now()
            action.save(update_fields=['status', 'decided_at'])
    if expired:
        raise ActionError("Taklif muddati ötgan. AI'dan qayta tayyorlaşni söring.", status=410)

    with transaction.atomic():
        action = AIAdminAction.objects.select_for_update().filter(pk=action_id, user=user).first()
        if action is None or action.status != AIAdminAction.STATUS_PENDING:
            raise ActionError("Bu amal allaqaçon körib çiqilgan.", status=409)
        if not action.verify_token(token):
            raise ActionError("Tasdiq tokeni mos emas — preview özgargan bölişi mumkin.", status=403)
        if action.requires_typed_confirmation and (confirm_text or '').strip().upper() != CONFIRM_PHRASE:
            raise ActionError(f"Tasdiqlaş uçun '{CONFIRM_PHRASE}' sözini yozing.", status=400)
        tool = REGISTRY.get(action.tool_name)
        if tool is None or not tool.is_write:
            raise ActionError("Noma'lum amal turi.", status=400)

        action.decided_at = timezone.now()
        try:
            with transaction.atomic():  # savepoint: xato bölsa hammasi qaytariladi
                result = tool.execute(user, action.payload)
        except ToolError as exc:
            action.status = AIAdminAction.STATUS_FAILED
            action.error = str(exc)[:2000]
        except Exception as exc:
            logger.exception('AI admin execute xatosi: %s', action.tool_name)
            action.status = AIAdminAction.STATUS_FAILED
            action.error = f"Içki xatolik ({type(exc).__name__}). Özgarişlar bekor qilindi."
        else:
            action.status = AIAdminAction.STATUS_SUCCESS
            action.result = result
        action.executed_at = timezone.now()
        action.save(update_fields=['status', 'error', 'result', 'decided_at', 'executed_at'])

    _mirror_to_assistant_log(action)
    return action


def reject_action(action_id, user):
    with transaction.atomic():
        action = AIAdminAction.objects.select_for_update().filter(pk=action_id, user=user).first()
        if action is None:
            raise ActionError("Amal topilmadi.", status=404)
        if action.status != AIAdminAction.STATUS_PENDING:
            raise ActionError("Bu amal allaqaçon körib çiqilgan.", status=409)
        action.status = AIAdminAction.STATUS_REJECTED
        action.decided_at = timezone.now()
        action.save(update_fields=['status', 'decided_at'])
    _mirror_to_assistant_log(action)
    return action


def _mirror_to_assistant_log(action):
    """Mavjud umumiy admin audit jurnaliga ham yozadi (xatosi amalni buzmaydi)."""
    try:
        from accounts.models import AssistantActionLog
        AssistantActionLog.objects.create(
            user=action.user, action_code=f"ai_admin.{action.tool_name}"[:120],
            target_type='ai_admin_action', target_id=str(action.pk)[:64],
            description=f"[{action.status}] {action.description}"[:500],
            ip_address=action.ip_address,
            extra={'target': action.target_label[:300], 'error': action.error[:300]},
        )
    except Exception:
        logger.exception('AssistantActionLog yozilmadi')
