import os

from django.db.backends.signals import connection_created


def _optimize_sqlite(sender, connection, **kwargs):
    if connection.vendor == 'sqlite':
        cursor = connection.cursor()
        # ============================================================
        # BARQARORLIK + KÖP ÖYINÇILI YUKGA ÇIDAMLILIK
        # ------------------------------------------------------------
        # WAL işlatilmaydi: Windows'da (köp jarayon + antivirus + jarayonni
        # majburan töxtatiş) -wal/-shm fayllari buzilib, "malformed database
        # schema" / "disk I/O error" xatolariga olib kelgan.
        #   • journal_mode=DELETE — -wal/-shm fayllari umuman yaratilmaydi (xavfsiz).
        #   • synchronous=NORMAL  — FULL örniga. FULL har yozuvda fsync qilib
        #     yozuvni sekinlaştiradi; köp öquvçi bir vaqtda öynaganda (real-time
        #     öyin yurişlari) yozuv qulfini uzoq uşlab, boşqa öquvçilar
        #     "Raqib yurmoqda"da qotib qolardi. NORMAL yozuvni tezlaştiradi →
        #     qulf qisqa uşlanadi → yurişlar tez tarqaladi. DELETE bilan birga
        #     ilova/antivirus/jarayon-töxtatishdan buzilmaydi (faqat tok öçişi
        #     kabi noyob holatda oxirgi yuriş yöqolişi mumkin — bu öyin uçun
        #     maqbul). Kerak bölsa yana FULL'ga qaytariş mumkin.
        # ============================================================
        # Linux production (cPanel): WAL — yoziş paytida öqiş bloklanmaydi.
        # DELETE rejimida bitta yozuv barça sahifalarni kuttirib qöyardi va
        # jarayonlar navbatda turib qolib hisob limitiga (EP) yetardi.
        # Windows'dagi buzilişlar sabab u yerda DELETE saqlanadi.
        # Qaytariş: .env da SQLITE_JOURNAL_MODE=DELETE va app restart.
        mode = (os.getenv('SQLITE_JOURNAL_MODE') or ('DELETE' if os.name == 'nt' else 'WAL')).upper()
        if mode not in ('WAL', 'DELETE'):
            mode = 'DELETE'
        try:
            cursor.execute(f"PRAGMA journal_mode={mode};")
        except Exception:
            pass  # boşqa jarayon band qilgan bölsa — joriy rejimda davom etadi
        cursor.execute("PRAGMA synchronous=NORMAL;")
        # Boşqa jarayon DB'ni band qilsa, xato bermay 30s kutadi
        cursor.execute("PRAGMA busy_timeout=30000;")
        cursor.execute("PRAGMA cache_size=-64000;")
        cursor.execute("PRAGMA temp_store=MEMORY;")


connection_created.connect(_optimize_sqlite)
