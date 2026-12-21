# Rencana perbaikan siklus hidup TaskBot

**Status usulan · 12 Desember 2026 · Dasar audit `forge` pada `30447c9`**

**Status 21 Desember 2026.** Tahap 1–3 selesai: F743 dan F744 lewat Lifecycle Q1, F745 lewat
API Q20, digabung ke `forge` pada 15 Desember (`4cda381`, `662aec1`).
[Catatan implementasi](../activities/2026-12-14-run-ownership-and-stop.md). Tahap 4 (F746)
dan tahap 5 (F747) dikerjakan W15 ([#27](https://github.com/refido/TaskBot/issues/27)) pada
21 Desember: hanya launcher yang menulis `finished`, stop berakhir dalam batas luar 180 detik
termasuk force dan pemeriksaannya, launcher memakai batas itu setelah GUI pemulainya hilang,
dan pasangan socket yang sudah tertutup dilepas setelah pengukuran membuktikan retensinya.
Skenario gabungan di bagian verifikasi integrasi lulus di lingkungan uji terisolasi (F802).
[Catatan W15](../activities/2026-12-21-lifecycle-gui-shutdown.md).
Paragraf berikut adalah riwayat. [Rekap 21 Desember](../activities/2026-12-21-plan-handoff-recap.md#2-open-work-register)

Rencana ini mencakup [audit F743–F747](../activities/2026-12-12-audit-lifecycle.md)
dan [indeks temuan](2026-11-23-findings.md). Per 14 Desember 2026 belum dimulai dan
menunggu jawaban [Lifecycle Q1](2026-11-26-plan-owner-questions-and-answers.md#lifecycle-plan-questions).
[Monitoring GUI](2026-12-12-plan-gui-live-monitor.md) hanya menyentuh sebagian F744 dan F746.
Belum ada persetujuan perubahan kontrak. Semua uji di bawah adalah pekerjaan mendatang.

## Urutan pengerjaan

| Tahap | Prioritas | Hasil yang harus dibuktikan | Ketergantungan |
| --- | --- | --- | --- |
| 0 | Persiapan | Reproduksi dan pembanding pada revisi yang sama | Sebelum mengubah kode |
| 1 · F743 | P1 | Hanya pemilik yang sah dapat memulihkan dan menyelesaikan run | Tahap 0 |
| 2 · F744 | P1 | Launcher CLI bertanggung jawab atas semua proses yang dimulainya | Kontrak kepemilikan tahap 1 |
| 3 · F745 | P2 | Akun yang belum mulai menghormati stop sebelum login | Tahap 0, integrasi dengan tahap 2 |
| 4 · F746 | P2 | Shutdown GUI berbatas waktu dan dapat diverifikasi | Mekanisme proses tahap 2 dan stop tahap 3 |
| 5 · F747 | P3 | Ukur retensi socket dan perbaiki jika terbukti | Pengukuran dapat dimulai sesudah tahap 0 |

Dahulukan F743 dan F744 sebagai satu kesatuan saat rilis. Mematikan supervisor
tidak menjamin pelaksana ikut berhenti. Pengambilalihan run harus tetap aman
ketika cleanup gagal. F747 dapat ditutup secara terpisah sesuai hasil pengukuran.

## Keputusan sebelum implementasi

| Topik | Rekomendasi | Batas perubahan |
| --- | --- | --- |
| Kepemilikan | Satu supervisor aktif per database aplikasi, dengan identitas eksekusi yang dapat divalidasi saat menulis | Konfirmasi topologi multi-host dan kebutuhan migrasi sebelum memilih mekanisme |
| Proses Windows | Evaluasi Job Object privat sejak pembuatan proses dan tempatkan kepemilikan pada launcher yang dapat tetap hidup setelah GUI ditutup | [DEC-079](2026-11-23-decisions.md) hanya mencakup harness. Penerapan produksi perlu keputusan tersendiri |
| Stop | Pertahankan batas antar-pelanggan, gunakan hasil stop yang sudah ada untuk akun yang dibatalkan sebelum login | Tinjau pemetaan laporan, API dan GUI sebelum menambah status atau mengubah kontrak |
| Waktu tunggu | Pertahankan batas luar GUI 180 detik. Ukur waktu finalisasi dan sisakan waktu untuk eskalasi serta verifikasi di dalam batas tersebut | Tetapkan anggaran CLI dari hasil uji. Timeout 30 detik saat ini berlaku per anak |

Catat pertanyaan pemilik yang perlu diputuskan di [register Q&A](2026-11-26-plan-owner-questions-and-answers.md)
dan keputusan yang sudah disetujui di [log keputusan](2026-11-23-decisions.md).
Jangan menyimpulkan proses mati hanya karena heartbeat terlambat, koneksi putus,
PID hilang dari satu pengamatan, atau satu berkas penanda tersedia.

## Tahap 0 · Pembanding dan keselamatan

1. Catat HEAD, platform, versi alat dan ID tes. Ulangi kedua probe pada
   [revisi audit](../activities/2026-12-12-audit-lifecycle.md#reproduksi-dan-batas-verifikasi).
   Simpan hasil sebelum dan sesudah untuk skenario yang sama.
2. Gunakan worktree terisolasi tanpa akses ke dotenv asli, akun sintetis dan
   shop loopback. Verifikasi host hasil resolusi dan nama database terhadap
   daftar izin uji eksplisit sebelum operasi DB. Jika tidak cocok, tandai
   pengujian DB tertahan dan lanjutkan pengujian lain yang aman.
3. Gunakan penghalang sinkronisasi pada titik klaim, persiapan, pengiriman
   dan finalisasi agar urutan kegagalan dapat diulang. Rekam hitungan login,
   klik, commit, proses dan handle tanpa data pelanggan atau rahasia.
4. Tambahkan tes regresi di setiap tahap. Buktikan tes mendeteksi perilaku lama
   atau mutasi yang mengembalikan cacat. Pertahankan ID dan asersi tes lama.

## Tahap 1 · F743 · Lindungi run aktif saat pemulihan

**Lokasi** — [supervise](../../api_worker.py),
[run_execution](../../src/controllers/run_execution.py) dan
[run_store](../../src/database/app_store/run_store.py).

1. Ambil hak eksklusif sebelum pemulihan startup, retensi dan klaim. Jika hak
   tidak diperoleh, hentikan supervisor kedua dengan alasan yang terlihat tanpa
   mengubah run. Pertahankan paralelisme akun di dalam kelompok yang sah.
2. Ikat setiap klaim dengan identitas eksekusi yang juga diketahui anak
   `--execute`. Rancang cara membuktikan anak telah berhenti lintas host.
   Kunci sepanjang koneksi supervisor saja tidak melindungi anak yang bertahan.
   Jika bukti tidak tersedia, tahan run dan blokir pengambilalihan otomatis.
3. Validasi status dan pemilik di bawah kunci baris sebelum perubahan pertama
   dalam transaksi. Cakup tautan laporan asinkron, hasil item, pelepasan item
   dan finalisasi. Tolak penulis lama tanpa perubahan parsial. Periksa jumlah
   baris yang diperbarui. Lindungi juga jalur gagal sebelum persiapan selesai.
4. Saat kepemilikan hilang, hentikan pekerjaan baru pada batas aman.
   Pemeriksaan DB tidak dapat membatalkan klik yang sudah terkirim. Pertahankan
   jurnal, hold dan review. Pulihkan hanya run yang terbukti terputus, sekali,
   tanpa menjalankan kembali penjualan. Pertahankan pembatasan ID setelah anak keluar.

**Kriteria lulus.** Perluas [tes PostgreSQL](../../tests/contract/test_api_app_store_postgres.py)
dan [tes supervisor](../../tests/contract/test_dedupe_supervisor.py).

| Skenario sintetis | Hasil wajib |
| --- | --- |
| B mulai ketika A aktif atau keduanya mulai serentak | Satu pemilik, tidak ada item aktif dilepas atau run aktif ditandai review |
| Supervisor A mati, anak A hidup atau statusnya tidak diketahui | B tidak memproses ulang item. Status ketidakpastian dapat didiagnosis |
| Anak A berhenti, lalu pemulihan dijalankan dua kali | Run terputus masuk review sekali. Item dan hold mengikuti aturan pemulihan lama |
| Penulis lama terlambat atau transaksi gagal setelah perubahan item | Tidak ada perubahan parsial pada item, tautan laporan, hitungan atau status akhir |
| Hak hilang setelah klik | Tidak ada klik ulang atau retry otomatis. Bukti transaksi tetap tersedia untuk review |

## Tahap 2 · F744 · Kendalikan seluruh proses launcher CLI

**Lokasi** — [main dan gui_main](../../taskbot_serve.py),
[server](../../api_server.py) dan [supervisor](../../api_worker.py).

1. Mulai blok cleanup sebelum spawn pertama. Catat setiap anak segera setelah
   dibuat. Jika spawn kedua gagal, hentikan dan tunggu anak pertama sambil
   mempertahankan exception asli. Jangan meluncurkan worker baru secara otomatis.
2. Gunakan jalur stop kooperatif yang sudah diteruskan sampai `--execute`.
   Buat direktori kontrol unik per peluncuran. Tangani Ctrl+C, kegagalan server,
   worker keluar dini dan stop berulang dengan satu prosedur yang aman diulang.
3. Satukan tenggat dengan jam monoton. Sediakan waktu untuk finalisasi,
   eskalasi terbatas pada proses milik launcher, lalu tunggu kembali setelah
   kill. Kegagalan satu anak tidak boleh melewati cleanup anak lain. Laporkan
   kegagalan cleanup terpisah dari penyebab awal dan pertahankan kode keluar
   untuk jalur yang tidak berubah.
4. Gunakan [pola harness](../../tests/harness/process_job.py) sebagai referensi
   desain Windows. Hindari impor runtime dari tes, pencarian nama proses dan
   penelusuran pohon berdasarkan PID yang dapat dipakai ulang. Jika isolasi
   tidak dapat dibentuk, batalkan startup sebelum pekerjaan dimulai. Uji
   kompatibilitas dengan `uv`, Playwright dan jalur non-Windows secara terpisah.

**Kriteria lulus.** Perluas [tes launcher](../../tests/unit/test_backend_launcher.py).
Uji spawn kedua gagal, Ctrl+C dua kali, server gagal saat worker aktif, anak
mengabaikan stop dan exception saat terminate. Probe lama harus menunjukkan
cleanup server pertama. Pada Windows gunakan anak dan cucu sintetis, kemudian
Firefox loopback. Verifikasi port bebas, semua proses milik launcher keluar,
handle ditutup dan proses pembanding tetap hidup. Kegagalan verifikasi harus
terlihat sebagai kegagalan shutdown.

## Tahap 3 · F745 · Hentikan akun sebelum login

**Lokasi** — [process_accounts](../../src/business_workflow/operator_run/process_account.py),
[AccountRunner](../../src/business_workflow/operator_run/account_runner.py),
[TransactionProcessor](../../src/business_workflow/customer_transaction/transaction_processor.py)
dan [agregasi](../../main.py).

1. Periksa stop sebelum menjadwalkan pekerjaan baru, ketika callback mulai,
   sebelum persiapan akun dan tepat sebelum membuka sesi atau melakukan login.
   Periksa kembali setelah menunggu sumber daya. Jika sesi terlanjur dibuat,
   tutup melalui context manager. Jalur tanpa sinyal tetap kompatibel.
2. Hasilkan satu hasil eksplisit per akun yang batal, termasuk pekerjaan
   yang belum diserahkan. Pertahankan urutan penyelesaian akun yang berjalan,
   batas paralelisme, pembatas laju bersama, item tersisa dan laporan akhir.
   Jangan mengisi hasil sukses palsu atau menyamakan stop dengan crash thread.
3. Pertahankan [aturan stop GUI](../activities/2026-12-05-gui-shutdown-review.md).
   Selesaikan pelanggan aktif sampai batas aman. Jangan memulai pelanggan
   berikutnya. Pertahankan batas satu pemulihan sesi, dua retry umum dan
   satu restart setelah update. Jangan reset anggaran saat stop. Setelah
   pengiriman, utamakan konfirmasi atau review atas permintaan berhenti.

**Kriteria lulus.** Perluas [tes executor](../../tests/unit/test_process_accounts.py),
[tes runner](../../tests/unit/test_account_runner.py) dan
[tes transaksi](../../tests/contract/test_transaction_processor.py).
Uji nol, satu dan banyak akun. Dengan dua akun dan satu thread, aktifkan stop
ketika akun pertama berjalan. Akun kedua harus menghasilkan nol browser, login
dan klik. Uji juga stop saat sesi sudah dibuat, saat retry dan setelah klik.
Cocokkan hasil per akun, ringkasan CLI, status API dan tampilan GUI.
Jika callback tetap dipanggil untuk mencatat pembatalan, ukur efek samping
aktual sebagai kriteria utama.

## Tahap 4 · F746 · Pastikan shutdown GUI tetap selesai saat terjadi error

**Lokasi** — [gui_main](../../taskbot_serve.py) dan [monitor Rust](../../gui/src/backend/mod.rs).

1. Pisahkan penulisan stop file, penantian anak, penghentian paksa, drain
   output, join pembaca dan penutupan handler. Beri setiap sumber daya jalur
   cleanup sendiri meskipun langkah sebelumnya melempar exception.
2. Gunakan batas waktu tahap 2 pada launcher meski GUI sudah lepas. Jika
   penulisan stop gagal, tampilkan sebab dan pertahankan kendali atas backend.
   Bedakan kegagalan mengirim permintaan dari penghentian yang sudah dimulai.
   Pertahankan konfirmasi untuk aktivitas aktif atau tidak diketahui.
3. Selaraskan kontrak `finished` di Python dan Rust. Jangan menandai selesai
   hanya berdasarkan keluarnya launcher. Tampilkan keadaan tidak terverifikasi
   jika bukti proses kosong hilang dan pertahankan log diagnostik.
   Menutup GUI dengan sengaja sambil membiarkan backend aktif harus tetap bisa dilakukan.

**Kriteria lulus.** Perluas [tes Python](../../tests/unit/test_backend_launcher.py)
dan [tes Rust](../../gui/src/backend/tests.rs). Simulasikan direktori hilang,
izin tulis ditolak, pipe penuh, handler gagal, launcher keluar lebih awal,
anak macet dan stop berulang. Uji stop normal, paksa dan tutup GUI tanpa stop.
Verifikasi durasi, status GUI, rotasi log, pembaca selesai, handler ditutup,
serta tidak ada penanda sukses palsu. Backend yang sengaja dibiarkan aktif
harus tetap dapat bekerja dan dihentikan lewat jalur yang didukung.

## Tahap 5 · F747 · Ukur retensi WebSocket sebelum mengubah kode

**Lokasi** — [PlaywrightSession](../../src/web_automation/browser_session/playwright_session.py),
[tes sesi](../../tests/unit/test_playwright_session.py) dan
[tes integrasi shadow](../../tests/integration/test_rekap_shadow.py).

1. Bandingkan shadow nonaktif, aktif tanpa reconnect, dan aktif dengan
   reconnect berulang pada beban loopback yang sama. Ukur pasangan tersimpan,
   koneksi aktif, handle dan memori proses Python serta browser setelah
   pemanasan, setiap kelompok reconnect, mode baca dan teardown.
2. Jalankan sedikitnya lima kali per skenario. Laporkan median, rentang dan
   tren per kelompok. Bedakan referensi Python yang tertahan dari koneksi
   jaringan aktif. Jangan menyimpulkan leak hanya dari kenaikan memori sesaat.
3. Jika referensi usang terus bertambah, lepaskan pasangan yang terbukti
   selesai tanpa mengubah penerusan penutupan socket. Kosongkan referensi
   saat teardown termasuk startup parsial dan jalur keluar awal. Jangan
   memanggil close pada route yang belum terhubung. Jika bukti belum cukup,
   pertahankan status PARTIAL dan dokumentasikan batas pengamatan.

**Kriteria lulus.** Setelah perbaikan, jumlah pasangan mengikuti koneksi aktif
dan kembali nol setelah teardown. Sertakan uji kegagalan close dan cleanup
berulang. Semua endpoint aktif harus terputus sebelum pembacaan privat.
Tidak ada request, klik atau waktu tunggu tambahan di jalur penjualan.
Jika masalah tidak muncul, simpan hasil dan cakupan uji tanpa mengklaim
perbaikan atau mengubah kode secara spekulatif.

## Verifikasi integrasi dan pemulihan versi

Jalankan dari lingkungan uji tahap 0. Mulai dengan kelompok tes yang disentuh.
Perintah berikut merupakan panduan eksekusi setelah implementasi.

```powershell
uv run --locked pytest tests/unit/test_backend_launcher.py tests/unit/test_process_accounts.py
uv run --locked pytest tests/unit/test_account_runner.py tests/contract/test_transaction_processor.py
uv run --locked pytest tests/unit/test_playwright_session.py tests/integration/test_rekap_shadow.py
uv run --locked pytest tests/contract/test_dedupe_supervisor.py
```

Jalankan tes PostgreSQL dan suite penuh hanya setelah verifikasi target DB
serta koordinasi penggunaan infrastruktur uji. Gunakan `CARGO_TARGET_DIR`
unik di worktree untuk build dan tes GUI. Hapus hanya direktori sementara
milik sesi setelah hasil dicatat.

```powershell
uv run --locked pytest tests/contract/test_api_app_store_postgres.py
cargo test --locked --manifest-path gui/Cargo.toml
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
uv run --locked pytest
```

- Jalankan golden master sesuai [rencana migrasi tes](2026-11-29-plan-playwright-test-migration.md).
  Kegagalan atau bukti yang belum tersedia tetap menghalangi penerimaan.
  Bandingkan hasil berdasarkan ID tes, status run, laporan, jurnal dan efek DB.
- Ulangi skenario gabungan server mati setelah klik, supervisor baru mulai,
  anak lama terlambat selesai dan GUI meminta stop. Pastikan satu pengiriman,
  tanpa klaim ulang prematur, tanpa penimpaan status dan tanpa proses tertinggal.
- Sebelum peluncuran, hentikan klaim baru dan verifikasi semua pelaksana lama
  telah selesai. Jangan campur worker lama dan baru selama transisi kepemilikan.
  Jika ditemukan regresi, tahan pekerjaan baru, amankan bukti dan rekonsiliasi
  run yang tidak pasti. Kembalikan versi sebelumnya hanya jika data dan skema
  kompatibel serta tidak ada pelaksana lama yang masih bisa menulis.
- Catat revisi, perintah, hasil, bukti sebelum dan sesudah, batasan dan
  keputusan tersisa di [folder aktivitas](../activities/). Perbarui status
  tiap temuan berdasarkan bukti. Pisahkan kelulusan tes lokal, verifikasi
  independen dan persetujuan rilis pemilik.
