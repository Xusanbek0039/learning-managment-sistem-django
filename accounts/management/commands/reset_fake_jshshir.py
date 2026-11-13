from django import forms
from django.core.management.base import BaseCommand
from django.db import transaction

from accounts.forms import parse_jshshir
from accounts.models import CustomUser, Message


class Command(BaseCommand):
    help = (
        "Soxta JŞŞIR kiritgan öquvçilarni topadi (masalan 11111111111111) va profilni "
        "qayta töldirişga yuboradi. Standart holatda faqat röyxatni körsatadi; "
        "özgartiriş uçun --apply bering."
    )

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true',
                            help="Özgarişlarni bazaga yoziş (busiz faqat röyxat çiqadi).")
        parser.add_argument('--only-ones', action='store_true',
                            help="Faqat 14 ta 1 kiritganlar (boşqa notöğri JŞŞIRlarga tegilmaydi).")
        parser.add_argument('--no-message', action='store_true',
                            help="Öquvçiga tizim xabari yuborilmasin.")

    @staticmethod
    def _problem(jshshir):
        """JŞŞIR soxta/notöğri bölsa sababi, töğri bölsa None."""
        value = ''.join((jshshir or '').split())
        if value == '1' * 14:
            return "14 ta 1"
        try:
            parse_jshshir(value)
        except forms.ValidationError as exc:
            return exc.messages[0]
        return None

    def handle(self, *args, **options):
        users = CustomUser.objects.exclude(jshshir__isnull=True).exclude(jshshir='').order_by('pk')
        found, other_roles = [], 0
        for user in users.iterator():
            problem = self._problem(user.jshshir)
            if not problem or (options['only_ones'] and problem != "14 ta 1"):
                continue
            if user.role != 'student':
                other_roles += 1  # profilni töldiriş eslatmasi faqat öquvçilarda işlaydi
                continue
            found.append((user, problem))

        for user, problem in found:
            self.stdout.write(f"  #{user.pk} {user.username} — {user.get_full_name() or '—'} | {user.jshshir} | {problem}")
        self.stdout.write(f"\nSoxta/notöğri JŞŞIR: {len(found)} ta öquvçi.")
        if other_roles:
            self.stdout.write(f"Öquvçi bölmagan {other_roles} ta foydalanuvçida ham bor — ularga tegilmadi.")

        if not options['apply']:
            self.stdout.write(self.style.WARNING("Heç narsa özgartirilmadi. Qöllaş uçun: --apply"))
            return

        with transaction.atomic():
            for user, _ in found:
                user.jshshir = None
                user.is_profile_completed = False
                user.is_verified = False
                user.save(update_fields=['jshshir', 'is_profile_completed', 'is_verified'])
                if not options['no_message']:
                    Message.objects.create(
                        recipient=user,
                        message_type='warning',
                        title="⚠️ Profilingizni qayta töldiring",
                        content=(
                            "Profilingizda kiritilgan JŞŞIR notöğri ekani aniqlandi va öçirildi.\n\n"
                            "Iltimos, profilingizni qayta töldiring: pasport (ID karta) dagi haqiqiy "
                            "14 xonali JŞŞIR yoki tuğilganlik guvohnomasi (metrika) seriyasi va "
                            "raqamini kiriting. Töğri ma'lumot sertifikatingizni tekşiriş uçun kerak."
                        ),
                    )
        self.stdout.write(self.style.SUCCESS(
            f"{len(found)} ta öquvçining JŞŞIRi öçirildi — keyingi kirişda profilni qayta töldiriş söraladi."
        ))
