"""Xaridor fikrlari API (coin/reviews.py ustida)."""
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.permissions import IsNotBlocked
from coin import reviews
from coin.models import Product, ProductPurchase, ProductReview
from .serializers import ProductReviewSerializer


def _pending_item(purchase, request):
    product = purchase.product
    return {
        'purchase_id': purchase.pk,
        'product_id': product.pk,
        'product_name': product.name,
        'product_token': product.token,
        'product_image': request.build_absolute_uri(product.image.url) if product.image else None,
        'delivered_at': purchase.review_requested_at,
    }


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsNotBlocked])
def pending_reviews(request):
    items = [_pending_item(p, request) for p in reviews.pending_reviews(request.user)[:10]]
    return Response({'count': len(items), 'results': items})


@api_view(['POST'])
@permission_classes([IsAuthenticated, IsNotBlocked])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def submit_review(request, pk):
    purchase = get_object_or_404(ProductPurchase.objects.select_related('product'), pk=pk, user=request.user)
    try:
        review = reviews.create_review(
            purchase, request.user,
            rating=request.data.get('rating'),
            content=request.data.get('content'),
            image=request.FILES.get('image'),
        )
    except ValidationError as exc:
        return Response({'error': ' '.join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
    remaining = reviews.pending_reviews(request.user).count()
    data = ProductReviewSerializer(review, context={'request': request}).data
    return Response({'review': data, 'remaining': remaining}, status=status.HTTP_201_CREATED)


class ProductReviewsView(generics.ListAPIView):
    serializer_class = ProductReviewSerializer
    permission_classes = [IsAuthenticated, IsNotBlocked]

    def get_queryset(self):
        get_object_or_404(Product.visible_to(self.request.user), pk=self.kwargs['pk'])
        return (ProductReview.objects.filter(product_id=self.kwargs['pk'], is_hidden=False)
                .select_related('user'))

    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        response.data['stats'] = reviews.review_stats(self.kwargs['pk'])
        return response
