from django.urls import path
from . import views
from . import review_views
from . import deco_views

urlpatterns = [
    # Xaridor fikrlari (yetkazilgandan keyin majburiy)
    path('reviews/pending/', review_views.pending_reviews, name='coin_pending_reviews'),
    path('purchases/<int:pk>/review/', review_views.submit_review, name='coin_submit_review'),
    path('products/<int:pk>/reviews/', review_views.ProductReviewsView.as_view(), name='coin_product_reviews'),

    # Coin summary
    path('summary/', views.coin_summary, name='coin_summary'),

    # Marketing stats (social proof, urgency, trending)
    path('market/stats/', views.market_stats, name='coin_market_stats'),

    # Products
    path('products/', views.ProductListView.as_view(), name='coin_products'),
    path('products/<int:pk>/', views.ProductDetailView.as_view(), name='coin_product_detail'),
    path('products/<int:pk>/comments/', views.ProductCommentsView.as_view(), name='coin_product_comments'),

    # Product actions
    path('products/<int:pk>/like/', views.toggle_like, name='coin_toggle_like'),
    path('products/<int:pk>/purchase/', views.purchase_product, name='coin_purchase_product'),
    path('products/<int:pk>/comments/add/', views.add_comment, name='coin_add_comment'),

    # 🎨 Bezaklar dökoni
    path('decos/', deco_views.deco_catalog, name='coin_deco_catalog'),
    path('decos/<slug:key>/buy/', deco_views.deco_buy, name='coin_deco_buy'),
    path('decos/<slug:key>/equip/', deco_views.deco_equip, name='coin_deco_equip'),

    # Purchases
    path('my-purchases/', views.MyPurchasesView.as_view(), name='coin_my_purchases'),
    path('purchases/<int:pk>/cancel/', views.cancel_purchase, name='coin_cancel_purchase'),

    # Transactions
    path('transactions/', views.CoinTransactionListView.as_view(), name='coin_transactions'),

    # Activity
    path('activities/', views.ActivityLogListView.as_view(), name='coin_activities'),

    # Premium
    path('premium/plans/', views.premium_plans, name='coin_premium_plans'),
    path('premium/request/', views.request_premium, name='coin_request_premium'),

    # Coin Transfer
    path('transfer/search/', views.search_user_for_transfer, name='coin_transfer_search'),
    path('transfer/initiate/', views.initiate_transfer, name='coin_transfer_initiate'),
    path('transfer/confirm/', views.confirm_transfer, name='coin_transfer_confirm'),
]
