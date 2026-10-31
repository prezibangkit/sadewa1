import os
import sys
import time
import ctypes
import subprocess
from datetime import datetime
from django.core.management.base import BaseCommand
from django.conf import settings
from notifications.models import InAppNotification, NotificationSetting


def play_bell_sound(audio_path):
    """
    Memutar suara audio lonceng SADEWA menggunakan Windows Multimedia API (winmm.dll).
    Berjalan secara native di Windows tanpa memerlukan library pihak ketiga.
    """
    if not os.path.exists(audio_path):
        return False
    try:
        winmm = ctypes.windll.winmm
        alias = f"sadewa_bell_{int(time.time() * 1000) % 100000}"
        # Tutup alias lama jika ada
        winmm.mciSendStringW(f'close {alias}', None, 0, None)
        # Buka file mp3
        res_open = winmm.mciSendStringW(f'open "{audio_path}" type mpegvideo alias {alias}', None, 0, None)
        if res_open == 0:
            winmm.mciSendStringW(f'play {alias} from 0', None, 0, None)
            return True
    except Exception as e:
        print(f"[WARN] Gagal memutar audio via MCI: {e}")
    return False


def show_windows_toast(title, message):
    """
    Menampilkan Windows Desktop Toast Notification (banner pop-up di pojok kanan bawah desktop Windows).
    """
    # Bersihkan kutip agar aman untuk PowerShell
    safe_title = str(title).replace("'", " ").replace('"', ' ').strip()
    safe_message = str(message).replace("'", " ").replace('"', ' ').replace("\n", " ").strip()[:180]

    ps_script = f"""
    [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
    $template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
    $textNodes = $template.GetElementsByTagName("text")
    $textNodes.Item(0).AppendChild($template.CreateTextNode("{safe_title}")) | Out-Null
    $textNodes.Item(1).AppendChild($template.CreateTextNode("{safe_message}")) | Out-Null
    $notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("SADEWA BP3 Curug")
    $toast = [Windows.UI.Notifications.ToastNotification]::new($template)
    $notifier.Show($toast)
    """

    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=5
        )
    except Exception:
        pass


class Command(BaseCommand):
    help = "Menjalankan pemantau notifikasi latar belakang SADEWA di Windows (tetap berbunyi meski browser ditutup)."

    def add_arguments(self, parser):
        parser.add_argument(
            '--interval',
            type=float,
            default=3.0,
            help='Interval pengecekan database dalam detik (default: 3 detik).'
        )
        parser.add_argument(
            '--test',
            action='store_true',
            help='Uji coba pemutaran suara lonceng dan notifikasi toast Windows sekarang lalu keluar.'
        )

    def handle(self, *args, **options):
        audio_path = os.path.join(settings.BASE_DIR, 'static', 'audio', 'notification_bell.mp3')
        interval = options.get('interval') or 3.0
        is_test = options.get('test', False)

        if is_test:
            self.stdout.write(self.style.SUCCESS("[UJI COBA] Memutar suara lonceng SADEWA dan mengirim Toast Desktop..."))
            played = play_bell_sound(audio_path)
            show_windows_toast("Uji Coba SADEWA", "Suara lonceng dan notifikasi desktop Windows berfungsi normal!")
            time.sleep(2)
            self.stdout.write(self.style.SUCCESS(f"[UJI COBA SELESAI] Status audio: {'Berhasil diputar' if played else 'Gagal diputar'}"))
            return

        # Ambil ID terakhir yang tersimpan saat ini agar tidak membunyikan notifikasi masa lalu
        latest_notif = InAppNotification.objects.order_by('-id').first()
        last_seen_id = latest_notif.id if latest_notif else 0

        self.stdout.write(self.style.SUCCESS("=" * 72))
        self.stdout.write(self.style.SUCCESS("   SADEWA DESKTOP BACKGROUND NOTIFIER (ASRAMA BP3 CURUG)"))
        self.stdout.write(self.style.SUCCESS("=" * 72))
        self.stdout.write(f"Status           : AKTIF & MEMANTAU DI LATAR BELAKANG WINDOWS")
        self.stdout.write(f"Berkas Audio     : {audio_path}")
        self.stdout.write(f"Interval Pantau  : {interval} detik")
        self.stdout.write(f"ID Terakhir Awal : {last_seen_id}")
        self.stdout.write(self.style.WARNING("-" * 72))
        self.stdout.write(self.style.WARNING(" PETUNJUK PENGGUNAAN:"))
        self.stdout.write(" 1. Anda DAPAT MENUTUP JENDELA BROWSER (Chrome / Edge / Firefox).")
        self.stdout.write(" 2. Program ini akan tetap berjalan di background komputer.")
        self.stdout.write(" 3. Komputer akan OTOMATIS BERBUNYI LONCENG & MUNCUL POPUP WINDOWS")
        self.stdout.write("    setiap ada Pemesanan Kamar, Pesanan Makanan, atau Laporan Kerusakan!")
        self.stdout.write(" 4. Tekan [Ctrl + C] kapan saja pada jendela ini untuk menghentikan.")
        self.stdout.write(self.style.SUCCESS("=" * 72))
        self.stdout.write("[INFO] Menunggu notifikasi operasional baru...\n")

        try:
            while True:
                time.sleep(interval)
                try:
                    setting = NotificationSetting.get_settings()
                    sound_enabled = setting.sound_enabled

                    new_notifs = InAppNotification.objects.filter(
                        id__gt=last_seen_id
                    ).order_by('id')

                    for notif in new_notifs:
                        last_seen_id = max(last_seen_id, notif.id)
                        now_str = datetime.now().strftime('%H:%M:%S')

                        # Bunyikan audio lonceng SADEWA jika diizinkan
                        if sound_enabled:
                            play_bell_sound(audio_path)

                        # Tampilkan banner pop-up Windows Desktop
                        category_display = notif.get_category_display()
                        toast_title = f"🔔 SADEWA: {notif.title}"
                        toast_body = f"[{category_display}] {notif.message}"
                        show_windows_toast(toast_title, toast_body)

                        self.stdout.write(self.style.SUCCESS(
                            f"[{now_str}] 🔔 NOTIFIKASI BARU ({category_display}): {notif.title}\n"
                            f"           Pesan: {notif.message[:120]}..."
                        ))
                except Exception as inner_e:
                    # Cegah aplikasi berhenti jika terjadi reconnect database sementara
                    time.sleep(2)
        except KeyboardInterrupt:
            self.stdout.write(self.style.WARNING("\n[INFO] Pemantau notifikasi latar belakang SADEWA dihentikan oleh pengguna."))
