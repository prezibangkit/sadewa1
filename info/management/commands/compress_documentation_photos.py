import os
import io
from PIL import Image as PILImage, ImageOps
from django.core.management.base import BaseCommand
from django.core.files.base import ContentFile
from info.models import Documentation, optimize_documentation_photo


class Command(BaseCommand):
    help = "Mengompresi seluruh foto dokumentasi kegiatan yang sudah tersimpan agar hemat ruang penyimpanan dan database."

    def add_arguments(self, parser):
        parser.add_argument(
            '--force',
            action='store_true',
            help='Paksa kompresi ulang seluruh foto meskipun ukurannya sudah di bawah 350 KB',
        )
        parser.add_argument(
            '--clean-orphans',
            action='store_true',
            help='Hapus file foto lama di folder media/documentation yang tidak lagi terhubung ke data dokumentasi manapun',
        )
        parser.add_argument(
            '--max-px',
            type=int,
            default=1600,
            help='Resolusi maksimal (lebar atau tinggi dalam pixel, default: 1600)',
        )
        parser.add_argument(
            '--quality',
            type=int,
            default=82,
            help='Kualitas kompresi JPEG (1-100, default: 82)',
        )

    def handle(self, *args, **options):
        force = options['force']
        clean_orphans = options['clean_orphans']
        max_px = options['max_px']
        quality = options['quality']

        docs = Documentation.objects.filter(photo__isnull=False).exclude(photo='')
        total_count = docs.count()

        if total_count == 0:
            self.stdout.write(self.style.WARNING("Tidak ada data dokumentasi dengan foto."))
            return

        self.stdout.write(self.style.MIGRATE_HEADING(
            f"=== Memulai Optimasi Foto Dokumentasi Kegiatan ({total_count} data) ==="
        ))

        total_original_bytes = 0
        total_compressed_bytes = 0
        processed_count = 0
        skipped_count = 0

        for doc in docs:
            if not doc.photo:
                continue

            try:
                photo_path = doc.photo.path
            except Exception:
                photo_path = None

            if not photo_path or not os.path.exists(photo_path):
                self.stdout.write(self.style.WARNING(f"[-] #{doc.id} {doc.title}: Berkas foto fisik tidak ditemukan di disk."))
                continue

            orig_size = os.path.getsize(photo_path)
            total_original_bytes += orig_size

            # Cek apakah sudah kecil dan tidak dipaksa
            if not force and orig_size <= 350 * 1024:
                try:
                    with PILImage.open(photo_path) as test_img:
                        w, h = test_img.size
                        if w <= max_px and h <= max_px:
                            total_compressed_bytes += orig_size
                            skipped_count += 1
                            self.stdout.write(f"[=] #{doc.id} {doc.title}: Sudah berukuran ideal ({orig_size / 1024:.1f} KB, {w}x{h}px). Dilewati.")
                            continue
                except Exception:
                    pass

            try:
                with open(photo_path, 'rb') as f:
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

                # Tulis ulang file terkompresi
                with open(photo_path, 'wb') as f:
                    f.write(compressed_data)

                new_size_bytes = len(compressed_data)
                total_compressed_bytes += new_size_bytes
                processed_count += 1
                saved_pct = (1 - (new_size_bytes / orig_size)) * 100 if orig_size > 0 else 0

                self.stdout.write(self.style.SUCCESS(
                    f"[✓] #{doc.id} {doc.title}: {orig_size / 1024:.1f} KB ➔ {new_size_bytes / 1024:.1f} KB (-{saved_pct:.1f}%) [{new_size[0]}x{new_size[1]}px]"
                ))

            except Exception as e:
                total_compressed_bytes += orig_size
                self.stdout.write(self.style.ERROR(f"[x] #{doc.id} {doc.title}: Gagal mengompresi ({e})"))

        saved_total_bytes = total_original_bytes - total_compressed_bytes
        self.stdout.write(self.style.MIGRATE_HEADING("=== Selesai ==="))
        self.stdout.write(
            f"Diproses: {processed_count} foto | Dilewati (sudah ideal): {skipped_count} foto\n"
            f"Ukuran Awal : {total_original_bytes / (1024 * 1024):.2f} MB\n"
            f"Ukuran Akhir: {total_compressed_bytes / (1024 * 1024):.2f} MB\n"
            f"Total Penghematan Ruang: {saved_total_bytes / (1024 * 1024):.2f} MB ({((saved_total_bytes / total_original_bytes) * 100) if total_original_bytes > 0 else 0:.1f}%)"
        )

        if clean_orphans:
            from django.conf import settings
            doc_media_dir = os.path.join(settings.MEDIA_ROOT, 'documentation')
            if os.path.exists(doc_media_dir):
                used_rel_paths = set(Documentation.objects.exclude(photo='').values_list('photo', flat=True))
                orphans_removed = 0
                orphans_bytes = 0
                for fname in os.listdir(doc_media_dir):
                    rel = f"documentation/{fname}"
                    if rel not in used_rel_paths:
                        full_fpath = os.path.join(doc_media_dir, fname)
                        if os.path.isfile(full_fpath):
                            fsize = os.path.getsize(full_fpath)
                            try:
                                os.remove(full_fpath)
                                orphans_removed += 1
                                orphans_bytes += fsize
                                self.stdout.write(self.style.WARNING(f"[x] Menghapus foto yatim (tidak terpakai): {fname} ({fsize / 1024:.1f} KB)"))
                            except Exception as err:
                                self.stdout.write(self.style.ERROR(f"Gagal menghapus {fname}: {err}"))
                self.stdout.write(self.style.SUCCESS(
                    f"Pembersihan Selesai: {orphans_removed} file yatim dihapus, ruang terbebas: {orphans_bytes / (1024 * 1024):.2f} MB."
                ))
