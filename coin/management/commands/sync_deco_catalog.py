from django.core.management.base import BaseCommand

from coin.deco_sync import sync_catalog
from coin.models import DecoItem


class Command(BaseCommand):
    help = "Bezaklar katalogini (coin/deco_catalog.py) bazaga yozadi."

    def add_arguments(self, parser):
        parser.add_argument('--reset-prices', action='store_true', help="Admin özgartirgan narxlarni ham katalogdagiga qaytaradi")

    def handle(self, *args, **opts):
        created, updated = sync_catalog(DecoItem, keep_admin_edits=not opts['reset_prices'])
        self.stdout.write(self.style.SUCCESS(f"Bezaklar: {created} ta qöşildi, {updated} ta yangilandi."))
