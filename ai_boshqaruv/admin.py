from django.contrib import admin

from .models import AIAdminAction, AIAdminConversation


@admin.register(AIAdminAction)
class AIAdminActionAdmin(admin.ModelAdmin):
    """Audit jurnali — faqat öqiş uçun (yozuvlarni tahrirlab bölmaydi)."""
    list_display = ('created_at', 'user', 'tool_name', 'operation_type', 'status', 'target_label')
    list_filter = ('status', 'operation_type', 'tool_name')
    search_fields = ('description', 'target_label', 'instruction', 'user__username')
    readonly_fields = [f.name for f in AIAdminAction._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


@admin.register(AIAdminConversation)
class AIAdminConversationAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'title', 'is_archived', 'updated_at')
    list_filter = ('is_archived',)
    readonly_fields = ('user', 'title', 'created_at', 'updated_at')
