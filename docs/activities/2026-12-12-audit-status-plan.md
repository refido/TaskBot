# Audit status implementasi plan TaskBot

12 Desember 2026 · `forge` lokal `30447c91340f4826c28bd5ee871db3d334739767`

Dari 14 berkas bernama `*-plan-*.md`, 13 berisi rencana implementasi dan satu
merupakan [register Q&A pemilik](../plans/2026-11-26-plan-owner-questions-and-answers.md).
Hasilnya **5 selesai, 2 ongoing, 4 partial, 2 belum mulai**. Dua dokumen Rekap
membahas sebagian pekerjaan yang sama. Hitungan ini berdasarkan dokumen,
sehingga tidak dapat digunakan sebagai persentase penyelesaian produk.

## Cara membaca hasil

- **Selesai** berarti paket implementasi yang disepakati tersedia di Forge.
  Persetujuan operasional, perluasan cakupan dan bukti tambahan dicatat terpisah.
- **Ongoing** berarti ada implementasi lanjutan di branch lokal yang belum
  terintegrasi. Kedua plan ini masih partial jika hanya melihat Forge.
  Aktivitas manusia saat ini tidak dapat disimpulkan dari branch.
- **Partial** berarti sebagian fitur sudah masuk Forge dan masih ada paket
  utama yang belum terpenuhi tanpa branch lanjutan terpisah yang teridentifikasi.
- **Belum mulai** berarti tidak ditemukan implementasi khusus plan di Forge
  atau branch fitur lokal yang diperiksa. Desain, audit dan eksperimen awal
  tidak dihitung sebagai implementasi.

## Selesai implementasi

| Plan | Bukti yang diperiksa | Batas penerimaan |
| --- | --- | --- |
| [Modernization](../plans/2026-11-23-plan-modernization.md) | Merge `111f070`, fase 1–5 dan [penerimaan panduan](2026-11-25-operator-quick-guide.md) | Cakupan dummy shop lokal. Tidak membuktikan kesiapan deployment. |
| [Database customer selection](../plans/2026-11-25-plan-database-customer-selection.md) | DB1 `c3ff125`, DB2–DB6 `cab8fbe`, [perbandingan operator](2026-11-28-db2-db6-operator-comparison.md) dan DEC-022 | DB3–DB4 merupakan latihan pada database uji. DB5 mempertahankan indeks lama. Persetujuan DB6 untuk antrean API tidak mencakup adopsi skema dan writer baru. Kesiapan mesin operasional belum diperiksa ulang. |
| [Project structure](../plans/2026-11-25-plan-project-structure.md) | R1–R10 termasuk [cleanup R10](2026-12-08-structure-r10-cleanup.md) di `7ff7a25`, [15 folder selesai dibersihkan](#cleanup-lokal-r10) dan [perekaman ulang arsip](2026-12-09-golden-archive-rerecord.md) | Plan masih mencatat review pemilik R9 tertunda. |
| [Split process_single_nik](../plans/2026-11-27-plan-split-process-single-nik.md) | Merge `dd05657` pada 27 November. [TransactionProcessor](../../src/business_workflow/customer_transaction/transaction_processor.py) memisahkan loop dan `_run_attempt` | Pemilik menyetujui hasil pada 29 November. |
| [Playwright test migration](../plans/2026-11-29-plan-playwright-test-migration.md) | [Register T0–T5](../plans/2026-11-26-plan-owner-questions-and-answers.md#L105), [bukti T5](2026-12-01-test-migration-t5.md) dan merge `80334a4` | Selesai untuk paket migrasi yang tercatat. [Matriks T4b](2026-12-01-test-migration-t4b.md) belum membuktikan penggantian semua kasus arsip. Golden master eksternal tetap wajib. |

Khusus T4b, [replay yang direkam](2026-12-09-golden-archive-rerecord.md)
mencakup `remote_only` dan `after_begin`. Bukti tersebut tidak menutup pemetaan
kandidat `after_stage` dan `before_commit`. Jangan menandai seluruh matriks
ekuivalen sebelum bukti per kasus tersedia.

## Cleanup lokal R10

**Selesai 12 Desember 2026.** Sebelas folder kosong dan empat induk di
`src/` dihapus dari bawah ke atas tanpa penghapusan rekursif. Pemeriksaan
`Test-Path` atas 15 target menghasilkan nol sisa. Tidak ada file terhapus,
`git status --short -- src` kosong dan `reports/` tidak disentuh.
Git tidak melacak direktori kosong. Hasil ini berlaku untuk checkout lokal.

Untuk memeriksa ulang, perintah berikut hanya menampilkan target yang masih ada.

```powershell
$paths = @(
    'application/dto', 'application/models', 'application/services',
    'infrastructure/browser/page_objects', 'infrastructure/browser',
    'infrastructure/config', 'infrastructure/database', 'infrastructure/reporting',
    'orchestration', 'pipelines/slider', 'pipelines', 'vision/puzzle', 'vision',
    'web/pages', 'web'
)
$paths | Where-Object { Test-Path -LiteralPath (Join-Path src $_) }
```

## Ongoing dengan implementasi di branch terpisah

| Plan | Ada di Forge | Pekerjaan tersisa |
| --- | --- | --- |
| [Rekap reconciliation](../plans/2026-12-05-plan-rekap-reconciliation.md) | Shadow fase 1, W1–W3 di `3adb8fc`, `674e852`, `ee0e8be` dan [RS4](2026-12-10-rekap-shadow-rs4.md) di `c002256` | Validasi pembacaan setelah RS4, integrasi settlement otomatis dan bukti pilot sesuai keputusan pemilik. |
| [Rekap settlement dan continuation](../plans/2026-12-06-plan-rekap-settlement-continuation.md) | [DEC-077](2026-12-10-unconfirmed-continue.md) di `2a2ab49` mengizinkan kelanjutan terbatas setelah confirmation timeout dalam mode 1 dengan penyelesaian manual terawasi | Integrasikan P1–P5 dan aturan hold, sesuaikan dengan perubahan Forge terbaru, uji crash dan replay. Syarat settlement otomatis DEC-060 masih terbuka. |

Enam ujung branch berikut tidak menjadi ancestor `30447c9`. Semua worktree
bersih saat diperiksa dan commit terakhir masing-masing bertanggal 6 Desember.
Commit P5 sudah menjadi ancestor P5b. Tinjau perubahan tambahan P5b terhadap
P5 dan hindari menghitung keduanya sebagai dua integrasi independen.

| Paket | Branch lokal | HEAD | Bukti perubahan dibanding titik cabang |
| --- | --- | --- | --- |
| P1 | `refido/rekap-p2-settlement` | `49eb406` | Mesin settlement dan penyimpanan hasil |
| P2 | `refido/rekap-p2-receipt` | `00fa3f1` | Pencatatan receipt saat konfirmasi |
| P3 | `refido/rekap-p2-reconcile` | `d5cfbb7` | Perintah rekonsiliasi dan recovery |
| P4 | `refido/rekap-p2-day` | `081a0f6` | Pemeriksaan total harian |
| P5 | `refido/rekap-p2-reporting` | `2d3361a` | Laporan dan API settlement |
| P5b | `refido/rekap-p5b-holds` | `8d81f1a` | Penanganan hold dan proyeksi hasil |

## Partial di Forge

| Plan | Sudah diimplementasikan | Belum lengkap |
| --- | --- | --- |
| [Operator API](../plans/2026-11-28-plan-operator-api.md) | A0–A5 di `2f6bbf9`, antrean database, run-all dan tampilan recovery di [OpenAPI](../api/openapi.json) | A6 baru sebagian. Aksi recovery, inisialisasi database dan sync-report belum tersedia sebagai rangkaian endpoint. Bukti penerimaan pilot A7 belum lengkap. |
| [GUI](../plans/2026-11-29-plan-gui.md) | [Fase 1–3](2026-12-02-gui-phases-1-3.md), launcher, antrean, pembatalan serta [shutdown](2026-12-05-gui-shutdown-review.md) di `fd828a7` | Heartbeat worker, distribusi bertanda tangan dan bukti penerimaan pilot masih terbuka. Web dan kanal pembaruan bersifat opsional. |
| [CLI/API/GUI parity](../plans/2026-12-06-plan-cli-api-gui-parity.md) | [Wave 1](2026-12-06-parity-integration-wave1.md) `03dc5cc`, P3b `a90a4d3`, [1b](2026-12-07-parity-integration-wave1b.md) `c9d08a1` dan [1c](2026-12-08-parity-integration-wave1c.md) `3e8860d` | Masih ada selisih untuk aksi recovery, maintenance DB, ekspor sesi dan pemicu capture Rekap dari GUI. Bandingkan kontrak seluruh fitur dengan CLI sebelum menutup paket. |
| [Manual correction dan logging](../plans/2026-12-06-plan-manual-correction-and-logging.md) | LG1 tersedia lewat [logging_levels](../../src/shared/logging_levels.py) dan kontrak opsional. [Void sale](../../src/database/quota_delivery/sale_void.py) masuk di `fa37336` | MC1–MC6 untuk koreksi no-sale dari status belum terverifikasi belum terbukti lengkap. Void sale menangani penjualan yang sebelumnya sudah dikonfirmasi. |

[OpenAPI dengan semua switch](../api/openapi-all-switches.json) menambahkan
delapan path terhadap kontrak default, mencakup DB2 preview, riwayat standalone
dan diagnostik logging. Keberadaan kontrak opsional tidak membuktikan fitur
diaktifkan pada mesin operasional.

## Belum mulai implementasi

| Plan | Dasar penilaian | Langkah awal |
| --- | --- | --- |
| [Packaged backend](../plans/2026-12-05-plan-packaged-backend.md) | [Launcher GUI](../../gui/src/backend/mod.rs) masih menggunakan `uv` dan Python. [Paket GUI](../../gui/package/PORTABLE-README.md) belum menunjukkan backend mandiri. | Tentukan opsi packaging dan uji startup di mesin bersih. |
| [Lifecycle](../plans/2026-12-12-plan-lifecycle.md) | Saat audit awal di `30447c9`, [audit F743–F747](2026-12-12-audit-lifecycle.md) dan plan lokal tersedia. Probe awal hanya mereproduksi masalah. DEC-079 terbatas pada harness. | Mulai tahap 0, lalu F743 dan F744. F747 memerlukan pengukuran sebelum perubahan. |

### Perubahan setelah snapshot audit

[Implementasi GUI lokal](2026-12-12-gui-live-monitor.md) menambahkan deteksi
backend, kontrol sesi dan akses ringkasan. Beberapa perubahan menyentuh F744
dan F746. Kriteria keseluruhan plan lifecycle masih terbuka. Hitungan di atas
tetap merujuk pada snapshot Forge sebelum perubahan tersebut.

## Prioritas tindak lanjut

1. Lindungi kepemilikan run dan proses anak sebelum memperluas otomatisasi
   recovery. Gunakan skenario supervisor mati setelah klik dan anak masih aktif.
2. Tinjau keenam branch Rekap terhadap DEC-077 dan perlindungan batch yang
   lebih baru. Verifikasi tanpa pengiriman ulang sebelum membuka settlement otomatis.
3. Satukan daftar pekerjaan A6, parity dan koreksi manual agar API dan GUI
   memakai kontrak yang konsisten. Pisahkan persetujuan pilot dari implementasi.

## Verifikasi dan batas audit

Audit menggunakan sumber lokal, [keputusan pemilik](../plans/2026-11-23-decisions.md),
riwayat integrasi, diff branch, kontrak OpenAPI dan bukti tersimpan.
Ringkasan lama pada awal plan dapat mendahului merge. Untuk menilai implementasi,
utamakan kode dan ancestry. Untuk kewenangan operasional, gunakan keputusan pemilik.
Berkas lifecycle masih belum dilacak Git saat audit. Status remote tidak disegarkan.
Tidak ada tes aplikasi, akses database, pilot atau golden master baru.

Perintah pemeriksaan dari root repositori pada saat audit

```powershell
Get-ChildItem docs/plans -Filter '*-plan-*.md'
git status -sb
git log --first-parent --oneline
git worktree list
git branch --no-merged 30447c9
git merge-base --is-ancestor 2a2ab49 30447c9
git merge-base --is-ancestor 49eb406 30447c9
git merge-base --is-ancestor 2d3361a 8d81f1a
git diff --name-only 30447c9...49eb406
$default = (Get-Content docs/api/openapi.json -Raw | ConvertFrom-Json).paths
$all = (Get-Content docs/api/openapi-all-switches.json -Raw | ConvertFrom-Json).paths
$all.PSObject.Properties.Name | Where-Object { $_ -notin $default.PSObject.Properties.Name }
```

Ulangi pemeriksaan ancestry untuk setiap hash di tabel. Kode keluar 0
menunjukkan commit sudah masuk, 1 menunjukkan commit belum masuk melalui
riwayat tersebut. Periksa juga kode dan diff untuk integrasi melalui jalur lain.
