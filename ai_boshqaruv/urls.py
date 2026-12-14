from django.urls import path

from . import views

app_name = 'ai_boshqaruv'

urlpatterns = [
    path('', views.index, name='index'),
    path('api/conversation/', views.api_conversation, name='api_conversation'),
    path('api/chat/', views.api_chat, name='api_chat'),
    path('api/clear/', views.api_clear, name='api_clear'),
    path('api/actions/', views.api_actions, name='api_actions'),
    path('api/actions/confirm/', views.api_action_confirm, name='api_action_confirm'),
    path('api/actions/reject/', views.api_action_reject, name='api_action_reject'),
]
