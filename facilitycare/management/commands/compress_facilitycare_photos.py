import io
import os
from PIL import Image as PILImage, ImageOps
from django.conf import settings
from django.core.management.base import BaseCommand

from facilitycare.models import (
    CareReport,
    FACILITYCARE_PHOTO_MAX_PX,
    FACILITYCARE_PHOTO_QUALITY,
    FacilityMaintenanceReport,
)


class Command(BaseCommand):
    help = (
        "Mengompresi seluruh foto dokumentasi hasil kerja pada Laporan Perawatan Fasilitas "
        "(FacilityMaintenanceReport & CareReport) agar hemat ruang penyimpanan."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--force',
            action='store_true',
            help='Paksa kompresi ulang seluruh foto meskipun ukurannya sudah di bawah 250 KB',
        )
        parser.add_argument(
            '--clean-orphans',
            action='store_true',
            help='Hapus file foto lama di folder media/facilitycare/photos yang tidak lagi terhubung ke laporan manapun',
        )
        parser.add_argument(
            '--max-px',
            type=int,
            default=FACILITYCARE_PHOTO_MAX_PX,
            help=f'Resolusi maksimal (lebar atau tinggi dalam pixel, default: {FACILITYCARE_PHOTO_MAX_PX})',
        )
        parser.add_argument(
            '--quality',
            type=int,
            default=FACILITYCARE_PHOTO_QUALITY,
            help=f'Kualitas kompresi JPEG (1-100, default: {FACILITYCARE_PHOTO_QUALITY})',
        )

    def handle(self, *args, **options):
        force = options['force']
        clean_orphans = options['clean_orphans']
        max_px = options['max_px']
        quality = options['quality']

        # Kumpulkan semua path relatif unik dari FacilityMaintenanceReport dan CareReport
        maint_paths = list(
            FacilityMaintenanceReport.objects.filter(photo__isnull=False)
            .exclude(photo='')
            .values_list('photo', flat=True)
        )
        care_paths = list(
            CareReport.objects.filter(photo__isnull=False)
            .exclude(photo='')
            .values_list('photo', flat=True)
        )
        unique_rel_paths = list(dict.fromkeys(maint_paths + care_paths))

        if not unique_rel_paths:
            self.stdout.write(self.style.WARNING("Tidak ada data laporan perawatan dengan foto dokumentasi."))
        else:
            self.stdout.write(self.style.MIGRATE_HEADING(
                f"=== Memulai Kompresi Foto Dokumentasi Laporan Perawatan ({len(unique_rel_paths)} berkas) ==="
            ))

        total_original_bytes = 0
        total_compressed_bytes = 0
        processed_count = 0
        skipped_count = 0

        for rel_path in unique_rel_paths:
            full_path = os.path.join(str(settings.MEDIA_ROOT), rel_path)
            if not os.path.exists(full_path):
                self.stdout.write(self.style.WARNING(f"[-] {rel_path}: Berkas foto fisik tidak ditemukan di disk."))
                continue

            orig_size = os.path.getsize(full_path)
            total_original_bytes += orig_size

            ext = os.path.splitext(full_path)[1].lower()
            is_jpeg_ext = ext in ('.jpg', '.jpeg')

            if not force and is_jpeg_ext and orig_size <= 250 * 1024:
                try:
                    with PILImage.open(full_path) as test_img:
                        w, h = test_img.size
                        if w <= max_px and h <= max_px:
                            total_compressed_bytes += orig_size
                            skipped_count += 1
                            self.stdout.write(
                                f"[=] {rel_path}: Sudah ideal ({orig_size / 1024:.1f} KB, {w}x{h}px). Dilewati."
                            )
                            continue
                except Exception:
                    pass

            try:
                with open(full_path, 'rb') as f:
                    file_bytes = f.read()

                with PILImage.open(io.BytesIO(file_bytes)) as img:
                    try:
                        img = ImageOps.exif_transpose(img)
                    except Exception:
                        pass

                    if img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info):
                        bg = PILImage.new('RGB', img.size, (255, 255, 255))
                        rgba = img.convert('RGBA')
                        bg.paste(rgba, mask=rgba.split()[3])
                        img = bg
                    elif img.mode != 'RGB':
                        img = img.convert('RGB')

                    orig_w, orig_h = img.size
                    if orig_w > max_px or orig_h > max_px:
                        ratio = min(max_px / float(orig_w), max_px / float(orig_h))
                        new_size = (max(1, int(orig_w * ratio)), max(1, int(orig_h * ratio)))
                        resample_filter = getattr(PILImage, 'Resampling', PILImage).LANCZOS
                        img = img.resize(new_size, resample_filter)
                    else:
                        new_size = (orig_w, orig_h)

                    out_buf = io.BytesIO()
                    img.save(out_buf, format='JPEG', quality=quality, optimize=True, progressive=True)
                    compressed_data = out_buf.getvalue()

                if not force and len(compressed_data) >= orig_size and orig_w <= max_px and orig_h <= max_px:
                    total_compressed_bytes += orig_size
                    skipped_count += 1
                    self.stdout.write(
                        f"[=] {rel_path}: Hasil kompresi tidak lebih kecil ({orig_size / 1024:.1f} KB). Dilewati."
                    )
                    continue

                target_rel_path = rel_path
                target_full_path = full_path
                if not is_jpeg_ext:
                    base_rel = os.path.splitext(rel_path)[0]
                    candidate_rel = f"{base_rel}.jpg"
                    candidate_full = os.path.join(str(settings.MEDIA_ROOT), candidate_rel)
                    if os.path.exists(candidate_full) and candidate_full != full_path:
                        counter = 1
                        while os.path.exists(os.path.join(str(settings.MEDIA_ROOT), f"{base_rel}_{counter}.jpg")):
                            counter += 1
                        candidate_rel = f"{base_rel}_{counter}.jpg"
                        candidate_full = os.path.join(str(settings.MEDIA_ROOT), candidate_rel)
                    target_rel_path = candidate_rel
                    target_full_path = candidate_full

                with open(target_full_path, 'wb') as f:
                    f.write(compressed_data)

                if target_rel_path != rel_path:
                    FacilityMaintenanceReport.objects.filter(photo=rel_path).update(photo=target_rel_path)
                    CareReport.objects.filter(photo=rel_path).update(photo=target_rel_path)
                    try:
                        os.remove(full_path)
                    except OSError:
                        pass

                new_size_bytes = len(compressed_data)
                total_compressed_bytes += new_size_bytes
                processed_count += 1
                saved_pct = (1 - (new_size_bytes / orig_size)) * 100 if orig_size > 0 else 0

                self.stdout.write(self.style.SUCCESS(
                    f"[✓] {rel_path} -> {target_rel_path}: {orig_size / 1024:.1f} KB -> {new_size_bytes / 1024:.1f} KB (-{saved_pct:.1f}%) [{new_size[0]}x{new_size[1]}px]"
                ))
            except Exception as e:
                total_compressed_bytes += orig_size
                self.stdout.write(self.style.ERROR(f"[x] {rel_path}: Gagal mengompresi ({e})"))

        saved_total_bytes = total_original_bytes - total_compressed_bytes
        if unique_rel_paths:
            self.stdout.write(self.style.MIGRATE_HEADING("=== Selesai ==="))
            self.stdout.write(
                f"Diproses: {processed_count} foto | Dilewati (sudah ideal): {skipped_count} foto\n"
                f"Ukuran Awal : {total_original_bytes / (1024 * 1024):.2f} MB\n"
                f"Ukuran Akhir: {total_compressed_bytes / (1024 * 1024):.2f} MB\n"
                f"Total Penghematan Ruang: {saved_total_bytes / (1024 * 1024):.2f} MB "
                f"({((saved_total_bytes / total_original_bytes) * 100) if total_original_bytes > 0 else 0:.1f}%)"
            )

        if clean_orphans:
            photos_dir = os.path.join(str(settings.MEDIA_ROOT), 'facilitycare', 'photos')
            if os.path.exists(photos_dir):
                used_rel_paths = set(
                    FacilityMaintenanceReport.objects.exclude(photo='').values_list('photo', flat=True)
                ) | set(
                    CareReport.objects.exclude(photo='').values_list('photo', flat=True)
                )
                orphans_removed = 0
                orphans_bytes = 0
                for fname in os.listdir(photos_dir):
                    rel = f"facilitycare/photos/{fname}"
                    if rel not in used_rel_paths:
                        full_fpath = os.path.join(photos_dir, fname)
                        if os.path.isfile(full_fpath):
                            fsize = os.path.getsize(full_fpath)
                            try:
                                os.remove(full_fpath)
                                orphans_removed += 1
                                orphans_bytes += fsize
                                self.stdout.write(
                                    self.style.WARNING(f"[x] Menghapus foto yatim perawatan: {fname} ({fsize / 1024:.1f} KB)")
                                )
                            except OSError:
                                pass
                self.stdout.write(self.style.SUCCESS(
                    f"Pembersihan foto yatim selesai: {orphans_removed} file dihapus ({orphans_bytes / (1024 * 1024):.2f} MB dihemat)."
                ))
