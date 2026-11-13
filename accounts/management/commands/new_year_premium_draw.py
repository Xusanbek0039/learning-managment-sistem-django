from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts import new_year
from accounts.models import NewYearDraw, NewYearGift


class Command(BaseCommand):
    help = (
        "Yangi yil Premium qur'asi: 1-yanvar kuni sovğasini oçganlar orasidan tasodifiy ğoliblar. "
        "Odatda sayt özi 2-yanvarda ötkazadi; bu komanda qölda ötkaziş yoki natijani köriş uçun."
    )

    def add_arguments(self, parser):
        parser.add_argument('--year', type=int, default=None, help="Qaysi yil (standart: joriy yil).")

    def handle(self, *args, **options):
        year = options['year'] or timezone.localdate().year
        draw = NewYearDraw.objects.filter(year=year).first()
        if draw is None:
            if timezone.localdate() <= timezone.datetime(year, 1, 1).date():
                self.stdout.write(self.style.WARNING(f"{year}-yil 1-yanvari hali tugamadi — qur'a ötkazilmadi."))
                return
            new_year.run_premium_draw(year)
            draw = NewYearDraw.objects.get(year=year)
            self.stdout.write(self.style.SUCCESS(f"{year}-yil qur'asi ötkazildi."))
        else:
            self.stdout.write(f"{year}-yil qur'asi {timezone.localtime(draw.drawn_at):%d.%m.%Y %H:%M} da ötkazilgan.")
        winners = NewYearGift.objects.filter(kind='new_year', day__year=year, premium_won=True).select_related('user')
        total = NewYearGift.objects.filter(kind='new_year', day__year=year).count()
        self.stdout.write(f"Qatnaşçilar: {total} ta, ğoliblar: {winners.count()} ta")
        for gift in winners:
            self.stdout.write(f"  #{gift.user_id} {gift.user.username} — {gift.user.get_full_name() or '—'}")
