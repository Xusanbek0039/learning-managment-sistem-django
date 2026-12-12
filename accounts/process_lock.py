"""Fon ishlarini barça Passenger jarayonlarida emas, faqat bittasida işlatiş.

cPanel/CloudLinux hisob limiti (NPROC, EP, xotira) har bir thread'ni ham sanaydi.
Ilgari har yangi Passenger jarayoni özining AI va email sikllarini oçardi:
jarayon köpaygan sari threadlar ham köpayib, "Resource Limit Is Reached" çiqardi.

`hold_singleton_lock(name)` jarayon yaşagunça qulfni uşlab turadi. Jarayon
ölsa yoki Passenger uni töxtatsa, OT qulfni özi böşatadi va keyingi yangi
jarayon sikllarni qabul qiladi. Windows'da (lokal işlab çiqiş) fcntl yöq —
u yerda eski xatti-harakat saqlanadi (True qaytadi).
"""
import hashlib
import os
import tempfile

_held = {}


def hold_singleton_lock(name, base_dir=''):
    if name in _held:
        return True
    try:
        import fcntl
    except ImportError:
        return True
    key = hashlib.sha256(f'{base_dir}:{name}'.encode()).hexdigest()[:16]
    path = os.path.join(tempfile.gettempdir(), f'lms-{name}-{key}.lock')
    try:
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return False
    _held[name] = fd  # fd yopilmaydi: qulf jarayon tugagunça uşlanadi
    return True
