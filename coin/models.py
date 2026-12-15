from django.db import models
from django.conf import settings
from django.utils.crypto import get_random_string


def new_url_token():
    return get_random_string(12)


# =========================
# PRODUCTS
# =========================

class Product(models.Model):
    token = models.CharField(max_length=16, unique=True, default=new_url_token, editable=False)
    name = models.CharField(max_length=200, verbose_name="Mahsulot nomi")
    description = models.TextField(verbose_name="Mahsulot haqida")
    image = models.ImageField(upload_to='products/', verbose_name="Rasm")
    coin_price = models.PositiveIntegerField(verbose_name="Narxi (Coin)")
    stock = models.PositiveIntegerField(default=0, verbose_name="Omborda")
    is_active = models.BooleanField(default=True, verbose_name="Faol")
    premium_only = models.BooleanField(default=False, verbose_name="Faqat Premium uçun")
    public_at = models.DateTimeField(
        null=True, blank=True, verbose_name="Hamma uçun oçiladi",
        help_text="Şu vaqtgaça mahsulotni faqat Premium a'zolar köradi (erta kiriş). Böş = darhol.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Mahsulot"
        verbose_name_plural = "Mahsulotlar"

    def __str__(self):
        return self.name

    @classmethod
    def visible_to(cls, user):
        """Faol mahsulotlar; premium bölmaganlarga eksklyuziv va erta kiriş mahsulotlari körinmaydi."""
        from django.db.models import Q
        from django.utils import timezone
        from accounts.premium_bonus import is_active_premium

        qs = cls.objects.filter(is_active=True)
        if getattr(user, 'is_admin', False) or is_active_premium(user):
            return qs
        return qs.filter(premium_only=False).filter(
            Q(public_at__isnull=True) | Q(public_at__lte=timezone.now())
        )

    @property
    def is_early_access(self):
        from django.utils import timezone
        return bool(self.public_at and self.public_at > timezone.now())

    @property
    def likes_count(self):
        return self.likes.count()

    @property
    def comments_count(self):
        return self.comments.count()

    @property
    def review_stats(self):
        from django.db.models import Avg, Count
        agg = self.reviews.filter(is_hidden=False).aggregate(avg=Avg('rating'), count=Count('id'))
        return {'avg': round(agg['avg'], 1) if agg['avg'] else 0, 'count': agg['count']}


# =========================
# LIKES
# =========================

class ProductLike(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='likes')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='product_likes')
    created_at = models.DateTimeField(auto_now_add=True)
    coin_awarded = models.BooleanField(default=False)

    class Meta:
        unique_together = ('product', 'user')
        verbose_name = "Mahsulot like"
        verbose_name_plural = "Mahsulot likelari"

    def __str__(self):
        return f"{self.user} ❤️ {self.product}"


# =========================
# COMMENTS
# =========================

class ProductComment(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='comments')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='product_comments')
    content = models.TextField(verbose_name="Izoh")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Mahsulot izohi"
        verbose_name_plural = "Mahsulot izohlari"

    def __str__(self):
        return f"{self.user} → {self.product}"


# =========================
# PURCHASES
# =========================

class ProductPurchase(models.Model):
    STATUS_CHOICES = (
        ('pending', 'Kutilmoqda'),
        ('delivered', 'Yetkazilgan'),
        ('cancelled', 'Bekor qilingan'),
    )

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='purchases')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='purchases')
    coins_spent = models.PositiveIntegerField(verbose_name="Sarflangan coin")
    purchased_at = models.DateTimeField(auto_now_add=True)
    is_delivered = models.BooleanField(default=False, verbose_name="Yetkazildi")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending', verbose_name="Holat")
    cancelled_at = models.DateTimeField(null=True, blank=True, verbose_name="Bekor qilingan vaqt")
    review_requested_at = models.DateTimeField(
        null=True, blank=True, verbose_name="Fikr söralgan vaqt",
        help_text="Admin 'yetkazildi' deb belgilaganda qöyiladi — öquvçidan majburiy fikr söraladi.",
    )

    class Meta:
        ordering = ['-purchased_at']
        verbose_name = "Xarid"
        verbose_name_plural = "Xaridlar"

    def __str__(self):
        return f"{self.user} → {self.product}"

    @property
    def can_cancel(self):
        return self.status == 'pending' and not self.is_delivered

    @property
    def needs_review(self):
        return (self.status == 'delivered' and self.review_requested_at is not None
                and not ProductReview.objects.filter(purchase_id=self.pk).exists())


# =========================
# XARIDOR FIKRLARI (yetkazilgandan keyin majburiy)
# =========================

class ProductReview(models.Model):
    purchase = models.OneToOneField(ProductPurchase, on_delete=models.CASCADE, related_name='review',
                                    verbose_name="Xarid")
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='reviews', verbose_name="Mahsulot")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='product_reviews',
                             verbose_name="Xaridor")
    rating = models.PositiveSmallIntegerField(verbose_name="Baho (1–5)")
    content = models.TextField(verbose_name="Fikr")
    image = models.ImageField(upload_to='product_reviews/', blank=True, verbose_name="Rasm")
    is_hidden = models.BooleanField(default=False, verbose_name="Yaşirilgan")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Xaridor fikri"
        verbose_name_plural = "Xaridor fikrlari"
        indexes = [models.Index(fields=['product', '-created_at'])]

    def __str__(self):
        return f"{self.user} → {self.product} ({self.rating}★)"


# =========================
# COIN TRANSACTIONS
# =========================

class CoinTransaction(models.Model):

    ACTION_TYPES = (
        ('add', 'Qöşildi'),
        ('remove', 'Ayirildi'),
        ('purchase', 'Xarid qilindi'),
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='coin_transactions'
    )

    amount = models.PositiveIntegerField(verbose_name="Coin miqdori")

    action = models.CharField(
        max_length=20,
        choices=ACTION_TYPES,
        verbose_name="Amal turi"
    )

    reason = models.CharField(max_length=255, blank=True, verbose_name="Sabab")

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Coin tranzaksiya"
        verbose_name_plural = "Coin tranzaksiyalar"
        indexes = [
            models.Index(fields=['user', '-created_at']),
            models.Index(fields=['user', 'action']),
        ]

    def __str__(self):
        sign = '+' if self.action == 'add' else '-'
        return f"{self.user} | {sign}{self.amount} coin"


# =========================
# ACTIVITY LOG
# =========================

class ActivityLog(models.Model):

    ACTION_TYPES = (
        ('login', 'Tizimga kirdi'),
        ('logout', 'Tizimdan çiqdi'),
        ('like_post', 'Postga like bosdi'),
        ('comment_post', 'Postga izoh qoldirdi'),
        ('like_product', 'Mahsulotga like bosdi'),
        ('comment_product', 'Mahsulotga izoh qoldirdi'),
        ('submit_homework', 'Vazifa topşirdi'),
        ('homework_graded', 'Vazifasi baholandi'),
        ('submit_test', 'Test topşirdi'),
        ('watch_video', 'Video kördi'),
        ('enroll_course', 'Kursga yozildi'),
        ('purchase_product', 'Mahsulot sotib oldi'),
        ('earn_coins', 'Coin oldi'),
        ('deploy_create', 'Loyiha deploy qildi'),
        ('deploy_edit', 'Loyihani tahrirladi'),
        ('deploy_delete', "Loyihani öçirdi"),
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='activities'
    )

    action_type = models.CharField(max_length=30, choices=ACTION_TYPES)
    description = models.TextField(verbose_name="Tavsif")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Faollik"
        verbose_name_plural = "Faolliklar"
        indexes = [
            models.Index(fields=['user', '-created_at']),
            models.Index(fields=['user', 'action_type']),
        ]

    def __str__(self):
        return f"{self.user} - {self.get_action_type_display()}"


# =========================
# COIN TRANSFERS
# =========================

class CoinTransfer(models.Model):
    """Foydalanuvçilar örtasida coin ötkazmalar"""
    
    STATUS_CHOICES = (
        ('pending', 'Kutilmoqda'),
        ('completed', 'Bajarildi'),
        ('cancelled', 'Bekor qilingan'),
    )
    
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='sent_transfers',
        verbose_name="Yuboruvçi"
    )
    receiver = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='received_transfers',
        verbose_name="Qabul qiluvçi"
    )
    amount = models.PositiveIntegerField(verbose_name="Miqdor")
    fee = models.PositiveIntegerField(verbose_name="Xizmat haqqi (10%)")
    total_deducted = models.PositiveIntegerField(verbose_name="Jami yeçilgan")
    verification_code = models.CharField(max_length=6, blank=True, verbose_name="Tasdiqlaş kodi")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending', verbose_name="Holat")
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    
    class Meta:
        ordering = ['-created_at']
        verbose_name = "Coin ötkazma"
        verbose_name_plural = "Coin ötkazmalar"
        indexes = [
            models.Index(fields=['sender', '-created_at']),
            models.Index(fields=['receiver', '-created_at']),
            models.Index(fields=['status']),
        ]
    
    def __str__(self):
        return f"{self.sender} → {self.receiver} | {self.amount} coin"


# =========================
# PROMO KODLAR (Premium)
# =========================

class PromoCode(models.Model):
    """Premium a'zolar orasida işlaydigan promo kod.

    Egasi (owner) — kodni olgan Premium öquvçi; böş bölsa admin yaratgan kod.
    Har bir işlatiş [min_coins, max_coins] oraliğidan tasodifiy coin beradi.
    """
    code = models.CharField(max_length=24, unique=True, verbose_name="Kod")
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True,
        related_name='promo_codes', verbose_name="Egasi (Premium öquvçi)",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='created_promo_codes', verbose_name="Yaratgan admin",
    )
    max_uses = models.PositiveSmallIntegerField(default=3, verbose_name="Necha kişi işlata oladi")
    min_coins = models.PositiveIntegerField(default=100, verbose_name="Eng kam coin")
    max_coins = models.PositiveIntegerField(default=300, verbose_name="Eng köp coin")
    expires_at = models.DateTimeField(verbose_name="Amal qiliş muddati")
    is_active = models.BooleanField(default=True, verbose_name="Faol")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Promo kod"
        verbose_name_plural = "Promo kodlar"
        indexes = [models.Index(fields=['owner', '-created_at'])]

    def __str__(self):
        return self.code

    @property
    def uses_count(self):
        return self.redemptions.count()

    @property
    def uses_left(self):
        return max(0, self.max_uses - self.uses_count)

    @property
    def is_expired(self):
        from django.utils import timezone
        return self.expires_at <= timezone.now()

    @property
    def is_usable(self):
        return self.is_active and not self.is_expired and self.uses_left > 0

    @property
    def source_label(self):
        if not self.owner_id:
            return "IT Creative (admin)"
        return self.owner.full_name or self.owner.username


class PromoRedemption(models.Model):
    """Promo kod işlatilgani — chek uçun ham ma'lumot şu yerda."""
    promo = models.ForeignKey(PromoCode, on_delete=models.CASCADE, related_name='redemptions', verbose_name="Promo kod")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='promo_redemptions', verbose_name="Işlatgan",
    )
    coins = models.PositiveIntegerField(verbose_name="Berilgan coin")
    balance_after = models.IntegerField(default=0, verbose_name="Keyingi balans")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Promo kod işlatiliş"
        verbose_name_plural = "Promo kod işlatilişlari"
        constraints = [models.UniqueConstraint(fields=['promo', 'user'], name='uniq_promo_redemption_per_user')]
        indexes = [models.Index(fields=['user', '-created_at'])]

    def __str__(self):
        return f"{self.user} · {self.promo.code} · +{self.coins}"


# =========================
# COIN NARX PROMO KODLARI (hamma uçun, admin belgilaydi)
# =========================

class CoinPricePromo(models.Model):
    """Promo kod bilan tanga paketini maxsus narxda sotib oliş.

    Masalan: 10 000 tanga — oddiy foydalanuvçiga 17 000 söm, Premium'ga 7 000 söm.
    Kodni faollaştirgan öquvçining market narxiga (topup_pricing.pricing_data) qöşiladi;
    har bir öquvçi paketni bir marta şu narxda oladi.
    """
    code = models.CharField(max_length=24, unique=True, verbose_name="Promo kod")
    title = models.CharField(max_length=120, verbose_name="Nomi")
    coins = models.PositiveIntegerField(verbose_name="Tanga miqdori (paket)")
    price_regular = models.PositiveIntegerField(verbose_name="Oddiy foydalanuvçi narxi (söm)")
    price_premium = models.PositiveIntegerField(verbose_name="Premium narxi (söm)")
    max_uses = models.PositiveIntegerField(default=0, verbose_name="Jami xaridlar çegarasi (0 = çeklanmagan)")
    valid_until = models.DateTimeField(verbose_name="Amal qiliş muddati")
    is_active = models.BooleanField(default=True, verbose_name="Faol")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='created_coin_price_promos')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Coin narx promo kodi"
        verbose_name_plural = "Coin narx promo kodlari"

    def __str__(self):
        return self.code

    @property
    def is_expired(self):
        from django.utils import timezone
        return self.valid_until <= timezone.now()

    @property
    def used_count(self):
        return self.activations.filter(used_at__isnull=False).count()

    @property
    def is_usable(self):
        return self.is_active and not self.is_expired and (not self.max_uses or self.used_count < self.max_uses)

    def price_for(self, user):
        return self.price_premium if getattr(user, 'is_premium', False) else self.price_regular


class CoinPricePromoActivation(models.Model):
    promo = models.ForeignKey(CoinPricePromo, on_delete=models.CASCADE, related_name='activations')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='coin_price_promos')
    activated_at = models.DateTimeField(auto_now_add=True)
    used_at = models.DateTimeField(null=True, blank=True, verbose_name="Xarid qilingan vaqt")
    paid_som = models.PositiveIntegerField(default=0, verbose_name="Tölangan summa")

    class Meta:
        ordering = ['-activated_at']
        constraints = [models.UniqueConstraint(fields=['promo', 'user'], name='uniq_coin_price_promo_user')]

    def __str__(self):
        return f"{self.user} · {self.promo.code}"


# =========================
# 🎨 BEZAKLAR (raqamli mahsulotlar: ramka, ism effekti, banner, nishon...)
# Katalog: coin/deco_catalog.py · Körinish: coin/deco_assets.py · Saytga ulaniş: accounts/premium_deco.py
# =========================

class DecoItem(models.Model):
    SLOT_CHOICES = (
        ('frame', "Avatar ramkasi"), ('name', "Ism effekti"), ('banner', "Profil banneri"),
        ('badge', "Nishon"), ('title', "Unvon"), ('bgfx', "Profil fon effekti"),
        ('anim', "Avatar animatsiyasi"), ('cursor', "Sichqoncha izi"), ('theme', "Sayt mavzusi"),
        ('chat', "Chat uslubi"), ('bundle', "Töplam"),
    )
    RARITY_NAMES = {1: "Oddiy", 2: "Noyob", 3: "Epik", 4: "Afsonaviy"}

    key = models.SlugField(max_length=40, unique=True, verbose_name="Kalit")
    slot = models.CharField(max_length=10, choices=SLOT_CHOICES, verbose_name="Turi")
    name = models.CharField(max_length=80, verbose_name="Nomi")
    price = models.PositiveIntegerField(verbose_name="Narxi (coin)")
    params = models.JSONField(default=dict, blank=True, verbose_name="Körinişi")
    stock = models.PositiveIntegerField(null=True, blank=True, verbose_name="Cheklangan son",
                                        help_text="Böş = cheklanmagan. Son yozilsa — cheklangan nashr.")
    sold = models.PositiveIntegerField(default=0, verbose_name="Sotilgan")
    available_from = models.DateTimeField(null=True, blank=True, verbose_name="Sotuv boşlanişi")
    is_active = models.BooleanField(default=True, verbose_name="Faol")
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['sort_order', 'price']
        verbose_name = "Bezak"
        verbose_name_plural = "Bezaklar"

    def __str__(self):
        return f"{self.name} ({self.price} coin)"

    @property
    def rarity(self):
        p = self.price
        return 1 if p < 10000 else 2 if p < 20000 else 3 if p < 35000 else 4

    @property
    def is_limited(self):
        return self.stock is not None

    @property
    def left(self):
        return None if self.stock is None else max(0, self.stock - self.sold)

    @property
    def bundle_keys(self):
        return list(self.params.get('refs') or []) if self.slot == 'bundle' else []


class UserDeco(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='decos')
    item = models.ForeignKey(DecoItem, on_delete=models.PROTECT, related_name='owners')
    price_paid = models.PositiveIntegerField(default=0, verbose_name="Tölangan coin")
    via_bundle = models.ForeignKey(DecoItem, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name="Töplam orqali")
    is_equipped = models.BooleanField(default=False, verbose_name="Kiyilgan")
    acquired_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-acquired_at']
        verbose_name = "Foydalanuvçi bezagi"
        verbose_name_plural = "Foydalanuvçi bezaklari"
        constraints = [models.UniqueConstraint(fields=['user', 'item'], name='uniq_user_deco')]
        indexes = [models.Index(fields=['user', 'is_equipped'])]

    def __str__(self):
        return f"{self.user} → {self.item.name}"
