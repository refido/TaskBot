# Audit lintas plan · 22 Desember 2026

Poin 1 sampai 4, cabang `docs/dec22-plan-audit` dari `forge` `b71a5aa`.
Hanya dokumen. Tidak ada fitur yang dibangun, dan tidak ada yang dijalankan terhadap toko, database
atau jurnal asli.

Catatan ini melengkapi [register pekerjaan 21 Desember](2026-12-21-plan-handoff-recap.md#2-open-work-register).
Register itu tetap menjadi daftar W01 sampai W47. Yang baru di sini: urutan urgensi, koreksi
beberapa baris register, hasil review struktur dan GUI, serta paket untuk poin 5. Urutan kerja harian ada di
[handoff 22 Desember](../handoff/2026-12-22-handoff.md#9-prioritas-setelah-audit-lintas-plan).

**Status 24 Desember 2026.** Catatan ini adalah potret 22 Desember. Sejak itu paket poin 5 dibangun, dan
empat pertanyaan dijawab: Rekap pilot Q8 ya (DEC-096), Q11 belum ada contoh, Q7 tanpa login otomatis
(DEC-105), dan Database Q27 tidak (DEC-101). Recovery 1c dan bagian login dari tahap 3 ditutup. Urutan
sekarang ada di [handoff 24 Desember](../handoff/2026-12-24-handoff.md#prioritas-berikutnya).

## 1. Ringkasan

1. **Paling mendesak untuk penjualan:** jalan buntu antara run antre dan recovery. Perbaikannya
   menunggu Rekap pilot Q8, yang sudah ditanyakan koordinator. Tes merahnya bisa dibuat sekarang.
2. **Paling terikat waktu:** riwayat bulanan kustomer. Aturan anomali tiga bulan sudah disetujui,
   tetapi tabel operasional tidak menyimpan riwayat "Max kuota reached" per bulan (F812). Setiap
   bulan tanpa pencatatan menunda aturan itu satu bulan.
3. **Fondasi yang belum ada:** P6, P10 dan P11 memerlukan tabel job umum "I1", yang ternyata belum
   pernah dibangun (F810). I1 termasuk rencana yang sudah disetujui.
4. **R11 sampai R16 sebaiknya diubah.** Bagian giliran supervisor dari R14 paling berguna. R15, R16
   dan bagian launcher dari R14 sebaiknya dicoret. Ini **usulan** yang belum disetujui, dan tidak
   ada paket poin 5 yang menunggunya.
5. **Palet maskot:** semua angka di rencana cocok saat dihitung ulang, tetapi rencananya belum
   lengkap. Tiga cacat kontras dan keadaan tombol sudah ada di GUI sekarang dan tidak perlu
   menunggu keputusan palet (F813 sampai F815).
6. **Phase 3 Rekap punya dua bagian.** Kelanjutan di dalam satu run sudah dibangun, tinggal gladi
   dan pilot. Recovery otomatis antar run adalah lingkup baru yang belum disetujui.

## 2. Cara memeriksa

- Dibaca: `AGENTS.md`, 21 file di `docs/plans/`, handoff 17, 21 dan 22 Desember, register 21
  Desember, dan catatan aktivitas yang menjadi buktinya.
- Klaim "sudah ada" dan "belum ada" dicek ke kode pada `b71a5aa`, bukan hanya ke teks plan.
- Review struktur memakai kosakata `codebase-design` (Matt Pocock): modul, interface, depth, seam,
  adapter, leverage, locality, dan uji hapus.
- Review GUI memakai Impeccable: mode Operate, `critique`, `colorize` dan audit native.
- Dua skrip sementara menghitung graf import dan rasio kontras. Keduanya tidak masuk repo.
- Tidak dilakukan: tes aplikasi, database, golden master, build GUI, tangkapan layar, fetch dan
  akses GitHub.

Arti kolom status:

| Status | Arti |
| --- | --- |
| Sudah ada | Kodenya ada di `forge`. Belum tentu terbukti di toko |
| Kurang bukti | Perlu data nyata, pengukuran atau pilot sebelum lanjut |
| Keputusan owner | Menunggu satu jawaban di register Q&A |
| Siap | Sudah disetujui atau tidak mengubah perilaku, dan bisa dimulai sekarang |

## 3. Urutan urgensi semua pekerjaan terbuka

### U1 · Sekarang: keselamatan penjualan dan batas waktu

| No | Pekerjaan | Sudah ada | Yang kurang | Status |
| --- | --- | --- | --- | --- |
| 1 | Periksa revisi dan sakelar yang berjalan (W46) | P0 menunjukkan kunci supervisor | Revisi backend tidak terlihat di mana pun | Langkah owner. [Packaging Q5](../plans/2026-11-26-plan-owner-questions-and-answers.md#packaging-q5--show-the-backend-revision-in-health-and-the-gui) membuatnya otomatis |
| 2 | Putuskan event review yang terbuka (W08, W12) | Aksi Recovery, F805 diperbaiki | Batalkan run antre dulu, lalu cocokkan dengan Rekap | Langkah owner |
| 3 | Jalan buntu antrean (lingkup baru: recovery antar run, tahap 0 dan 1a) | [Rencana](../plans/2026-12-22-plan-automatic-recovery.md) lengkap | Jalan buntu terbaca dari kode, belum direproduksi | Tahap 0 siap. Tahap 1a menunggu Rekap pilot Q8, dan 1b menyusul setelahnya |
| 4 | Riwayat bulanan kustomer | Aturan disetujui (Database Q16, Q23). Skema dan penulisnya sudah dilatih di DB3 dan DB4 | Tabel dan pencatatan operasional | Pencatatan siap. Tanpa pengisian mundur (Database Q27 dijawab tidak pada 23 Desember) |
| 5 | Penjualan tertahan nyata pertama dibanding Rekap (W09) | Settlement aktif | Belum ada satu pun contoh nyata | Kurang bukti |

### U2 · Berikutnya: disetujui dan bisa dikerjakan

| No | Pekerjaan | Sudah ada | Yang kurang | Status |
| --- | --- | --- | --- | --- |
| 6 | Tes tidak stabil (W17) | F779 dan F808 diperbaiki | F772, F791, F792 dan pengukuran ulang F755 | Siap |
| 7 | Matriks operasi API (W18) | 39 operasi bawaan | **18** operasi bersakelar, bukan 12 (F809) | Siap |
| 8 | Gladi stop dan restart settlement, termasuk kelanjutan di dalam run | Tes unit, kontrak dan PostgreSQL | Peta baris ke tes, dan penghentian proses nyata di harness | Siap |
| 9 | I1, lalu P6 (init database, sync ulang laporan) | Perintah CLI `init` dan `sync-report` | Tabel job, rute, layar (F810) | Siap |
| 10 | P4 tahap A: kebijakan Rekap yang benar-benar dipakai tiap run | Pilot 6 lulus (F770) | Pencatatan di metadata run dan tampilannya | Siap |
| 11 | I2, lalu P10 dan P11 | Tidak ada kodenya | Semuanya. Brief P11 sudah dikoreksi di audit ini | I2 siap. P10 dan P11 setelah I1 dan I2 |
| 12 | Cacat kontras dan tombol GUI (T0) | Warna status yang lulus sudah ada | Dipakai di semua tempat (F813 sampai F815) | Siap |
| 13 | Peran minimal untuk pemeliharaan (W22) | Usulan | Login penulis khusus | Keputusan owner untuk login baru |
| 14 | Tandai kustomer tertahan di pratinjau antrean (W25) | Data hold | Tampilannya | Setelah W09 |

### U3 · Menunggu satu keputusan atau satu bukti

| No | Pekerjaan | Menunggu |
| --- | --- | --- |
| 15 | Recovery antar run 1c, 2 dan 3 (lingkup baru) | Rekap pilot Q7; Q5 dan Q6; Q10. Penerapan otomatis juga menunggu gerbang pengamatan |
| 16 | Detail Rekap lebih dari satu halaman | Contoh bentuk datanya: Rekap pilot Q11 |
| 17 | Rilis #26 (W29) dan pilot DEC-060 (W28) | W09 |
| 18 | Aturan anomali di antrean | Tiga bulan riwayat dari no. 4 |
| 19 | Publikasi (W01 sampai W04, W47) | Publication Q1 dan Q2, serta pemeriksaan segar atas snapshot |
| 20 | Heartbeat (W44) | GUI Q8 |
| 21 | Palet maskot T2 sampai T4 (W35) | K1 sampai K4 |
| 22 | Uji coba koreksi manual (W16) | Owner, sesuai F787 |
| 23 | Penutupan A7 dan penerimaan GUI (W39, W45) | Operator API Q29 |
| 24 | Restrukturisasi R11 sampai R14 (W05) | Structure Q38 |

### U4 · Nanti atau dicoret

| Pekerjaan | Usulan |
| --- | --- |
| Installer bertanda tangan (W34) | Tunda. Biaya sertifikat belum diputuskan, dan ZIP dengan SHA-256 cukup untuk satu pengguna |
| Versi web (W43) | Tutup sampai ada perangkat kedua. GUI Q9 |
| Pagination laporan besar (W43) | Ukur dulu. Halaman kustomer sudah dipaginasi |
| Gate dan CI tes (W31, W32) | Tetap di daftar owner |

### Cakupan W01 sampai W47

Setiap baris register 21 Desember muncul satu kali di sini.

| Kelompok | Nomor W | Keadaan 22 Desember |
| --- | --- | --- |
| Selesai dibangun | W15, W16 | Menunggu langkah owner: build ulang GUI, dan gladi koreksi manual |
| Langkah owner sekarang | W08, W12, W46 | U1 no. 1 dan 2 |
| Langkah owner pada run berikutnya | W09, W10, W11 | W09 adalah gerbang W25, W28 dan W29 |
| Pemeriksaan owner lain | W13, W14 | Tidak berubah |
| Publikasi | W01, W02, W03, W04, W07, W47 | W04 dan W47 dijawab (DEC-093). Sisanya menunggu snapshot dan izin owner |
| Siap dikerjakan agen | W17, W18, W19, W20 | U2 no. 6, 7, 9 dan 10 |
| Siap, dengan prasyarat | W21 | I1 dan I2 dulu |
| Keputusan lalu dikerjakan | W05, W22, W44 | Structure Q38; login baru; GUI Q8 |
| Menunggu W09 | W25, W28, W29 | W28: bagian dalam run sudah dibangun |
| Database | W23, W40 | W23 tidak berubah. W40: aturan anomali naik ke U1 no. 4, sisanya tetap |
| Keputusan owner tanpa pekerjaan | W06, W31, W32, W33, W34, W35, W36, W37, W38, W39, W45 | Tidak berubah |
| Nanti | W24, W26, W27, W30, W41, W42, W43 | W24 dan W42 ikut R13 bila disetujui |

### Koreksi register 21 Desember

- **W18** menyebut 12 operasi bersakelar. Setelah koreksi manual digabung, jumlahnya 18 (F809).
- **W40** menyebut aturan anomali sebagai keputusan owner. Aturannya sudah diputuskan di Database
  Q16 dan Q23. Yang tersisa adalah pencatatan, dan pilihan pengisian mundur.
- **W15** dan **W16** sudah dibangun sesudah register dibuat.
- **W28** menyebut kelanjutan Phase 3 belum mulai. Itu tidak tepat untuk bagian di dalam satu run,
  lihat [bagian 7](#phase-3-rekap-dua-lingkup-yang-berbeda).

## 4. Review R11 sampai R16 (codebase-design)

Daftar asalnya ada di [review root 17 Desember](../handoff/2026-12-17-handoff.md#6-review-root-rekomendasi-dan-usulan).
Hasil ringkas dan status per butir juga ditulis di
[rencana struktur](../plans/2026-11-25-plan-project-structure.md#r11r16--revised-after-the-december-22-review).
Semuanya usulan sampai Structure Q38 dijawab. Kolom usulan menyebut urutan yang paling hemat, bukan
syarat teknis untuk paket lain.

| Butir | Temuan | Usulan |
| --- | --- | --- |
| R11 file root | `inspect_env.py` (15 baris) membaca `.env` asli dan mencetak panjang nilainya. Tidak ada pemanggil. Uji hapus: tidak ada kerumitan yang muncul di tempat lain | Hapus. File root lain tetap |
| R12 ekspor sesi | Tiga modul terakhir di `src/application` dan `src/infrastructure`. Pengimpornya hanya `user_sessions.py` dan tiga file tes | Paling hemat sebelum P10. P10 tetap bisa memanggil modul yang sekarang |
| R13 `main.py` tipis | `api_worker._run_accounts` mengimpor `main` dan memakai 14 namanya, termasuk yang privat. Alur yang sama ditulis dua kali | Jangan hanya pindah file. Buat satu modul komposisi run, nanti |
| R14 worker dan launcher | Dua hal yang berbeda, lihat di bawah | Pecah: R14a diusulkan, R14b dicoret |
| R15 `nik_region_mapping.json` | Satu pembaca (`nik_parser.py`) dan tiga daftar salinan harness. Memindahkannya tidak memberi leverage | Coret |
| R16 entry point konsol | Tidak ada pemanggil. Rencana paket memakai skrip dengan jalur absolut. Satu adapter berarti seam yang masih hipotetis | Coret, kecuali Packaging Q1 memilih jalur yang memerlukannya |

### R14a · Modul giliran supervisor

`supervise()` di `api_worker.py` mengurus lima hal sekaligus: kunci, retensi, klaim run, recovery
dan dedupe, lalu peluncuran proses anak. Setiap job punya sakelar mati sendiri, dan satu kesalahan
tak terduga mematikan job itu sampai worker dimulai ulang.

Lima rencana akan mengubah fungsi yang sama: recovery 1a sampai 1c, I1 dengan P6, proses anak P10
dan P11, heartbeat, dan recovery paralel. Hanya tiga tes yang menjalankannya
(`test_dedupe_supervisor.py` dua kali, `test_rekap_api_origin.py` sekali).

- **Interface yang diusulkan:** satu fungsi "jalankan satu giliran" yang menerima daftar job
  berurutan dan mengembalikan hasilnya: ada pekerjaan, kosong atau berhenti. Setiap job punya nama
  dan satu fungsi "ambil dan kerjakan satu".
- **Di balik interface:** urutan, satu pekerjaan per giliran, isolasi kegagalan, pemeriksaan stop,
  kunci dan retensi.
- **Seam-nya nyata:** recovery dan dedupe sudah menjadi dua adapter. I1 menjadi yang ketiga.
- **Permukaan tes:** interface itu sendiri dengan job palsu, tanpa database atau proses anak.
- **Langkah pertama tidak mengubah perilaku.** Urutan baru (recovery sebelum klaim) baru masuk
  bersama tahap 1a, setelah Rekap pilot Q8.
- **Bukan syarat.** I1, P6, P10 dan tahap 1a bisa menambah panggilan langsung di `supervise()`,
  seperti dedupe dan recovery sekarang. Tanpa R14a, setiap paket mengulang pola yang sama dan
  menambah risiko di fungsi yang memulai penjualan. Itu alasan urutannya, bukan penghalang.

### R14b · Launcher

`taskbot_serve.py` (504 baris) hanya memakai pustaka standar dan tidak mengimpor `src`. GUI
mencarinya di root, dan tesnya menyalin file itu sendirian. Modul ini sudah dalam: interface kecil,
isi besar. Memindahkannya menambah risiko tanpa leverage.

### R13 · Modul komposisi run

Pemanggilnya sudah dua, `main.main()` dan `api_worker._run_accounts`, jadi seam-nya nyata. Bila
dikerjakan, batasnya:

- golden master eksternal menyalin `main.py`, `nik_region_mapping.json` dan `src`;
- banyak tes menambal nama di `main`, dan dua tes mengganti `sys.modules["main"]`. Setiap patch yang
  pindah harus dibuktikan masih mencegat;
- dengan settlement aktif, `main.main()` menolak berjualan (DEC-091), jadi jalur worker adalah jalur
  yang hidup.

Kerjakan setelah paket poin 5 yang menyentuh `api_worker.py` selesai.

### Aturan import

Tabel "boleh mengimpor" di rencana struktur tidak lagi sama dengan kode:

| Import | Jumlah baris | Tempat |
| --- | --- | --- |
| `api` ke `database` | 8 | `db2_preview_routes.py`, `models.py`, `routes.py`, `run_diagnosis.py`, `run_evidence.py`, `run_summary.py` |
| `api` ke `reporting` | 1 | `run_summary.py` |
| `controllers` ke `business_workflow` | 3 | `rekap_recovery.py` |

Aturan proses yang penting tetap berlaku. Mengimpor `src.api.http` tidak memuat
`business_workflow`, `web_automation`, Playwright, OpenCV atau `rekap_recovery`. Usulannya: catat
pengecualian ini di tabel, bukan memindahkan kode. Uji AST yang lebih lengkap tetap ditunda
(Test migration Q3).

## 5. Review GUI dan palet maskot (Impeccable)

> ⚠️ DEGRADED: single-context (delegated run, no sub-agents)

Dibaca dari kode dan token pada `b71a5aa`. GUI tidak dibangun atau dilihat di layar, dan
`impeccable detect` tidak berlaku untuk Rust. `impeccable context` juga melaporkan bahwa nilai
`Platform: desktop` di PRODUCT.md tidak dikenali. Itu hanya dilaporkan, tidak diperbaiki.

### Yang sudah baik

- K5 selesai: ikon jendela 256 px dan tanda header 32, 48 dan 64 px ada di `gui/src/ui/brand.rs`,
  dengan tes. Keadaan kosong dan Help belum memakai maskot.
- Semua rasio kontras di bagian 6 dan jarak buta warna di bagian 7 rencana palet cocok saat
  dihitung ulang.
- Halaman kustomer di laporan sudah memakai halaman dan total dari API.

### Cacat yang ada sekarang

| Prioritas | Cacat | Ukuran | Perbaikan |
| --- | --- | --- | --- |
| P1 | Teks galat dan peringatan memakai warna bawaan egui, 11 tempat di 4 file (F813) | Galat 4,00 terang dan 3,60 gelap; peringatan 2,97 terang, di atas kartu. Minimal 4,5 | Pakai warna status yang sudah lulus |
| P1 | Fokus, hover dan tekan tombol utama hampir tidak terlihat di tema terang (F814) | Isi tetap. Tepi aktif berwarna sama dengan isinya, 1,00:1 | Buat `action::primary` membaca tema dan keadaan |
| P2 | Tepi field terlalu samar (F815) | 2,42 di kartu terang dan 2,73 di kartu gelap. Minimal 3 | Gelapkan atau terangkan satu token |
| P2 | Tombol Search menyalin gaya tombol utama | Satu salinan di `features/search/view.rs` | Pakai modul yang sama |
| P3 | Daftar Batches dan Runs membuka halaman berikut yang bisa kosong | "Next" aktif bila isinya tepat 50 | Tampilkan total, atau minta satu baris lebih |

### Yang kurang di rencana palet (F816)

- Belum ada token untuk isi kontrol diam dan hover, baris belang, tepi popup, isi field, dan teks
  galat atau peringatan. Tanpa itu, T2 akan meninggalkan abu-abu dingin bawaan egui di samping krem.
- Dua pasangan yang belum diuji ternyata gagal: peringatan di baris terpilih terang (4,44) dan
  gagal di baris terpilih gelap (4,10). Tepi field gelap di baris terpilih hanya 2,14.
- `text-faint` tidak dipakai kode mana pun.
- **T1 tidak perlu menunggu K1.** T1 hanya memusatkan warna, tanpa perubahan tampilan.

Usulan token dan rasionya ada di
[rencana palet](../plans/2026-12-17-plan-gui-mascot-palette.md#51-token-yang-ditambahkan-audit-22-desember).

### Butir GUI lain

| Butir | Keadaan | Usulan |
| --- | --- | --- |
| Heartbeat | Dashboard hanya menunjukkan kunci supervisor. `supervise()` terblokir selama proses anak berjalan, jadi heartbeat dari putaran itu akan terlihat basi di setiap run | Jangan membuat modul kesehatan terpisah. Simpan "aktivitas terakhir" di status worker yang ada. DEC-063 dan rencana GUI berbeda soal izinnya, lihat GUI Q8 |
| Installer bertanda tangan | Menunggu GUI Q4 dan Packaging Q1 sampai Q4 | Tetap ZIP. Kerjakan Packaging Q5 lebih dulu, karena berguna tanpa installer |
| Versi web | PRODUCT.md tidak merencanakannya, satu pemakai di PC yang sama, dan beberapa modul khusus Windows | Tutup. Seam-nya hipotetis |
| Pagination laporan | Rute `items` masih mengirim seluruh daftar, sedangkan rute kustomer sudah dipaginasi | Ukur laporan besar dulu. Bila perlu, tambahkan `limit` dan `offset` opsional |

Questions skipped: delegated run

## 6. Temuan baru

### F809 · VERIFIED · Eighteen switch-gated operations are outside the matrix

`docs/api/openapi.json` berisi 39 operasi dan `docs/api/openapi-all-switches.json` berisi 57.
`tests/contract/test_api_operation_matrix.py` hanya membaca file pertama. F783 mencatat 12 pada
21 Desember; koreksi manual menambah enam. Yang tidak tercakup: lima operasi DB2 preview, satu
diagnostics, dua standalone runs, dan sepuluh recovery.

### F810 · VERIFIED · The shared job table the parity plan builds on does not exist

P6, P10 dan P11 menulis "I1 job" sebagai prasyarat. Tidak ada tabel `maintenance_job` di
`db_query/migrations/` (003 sampai 009). Yang ada adalah `dedupe_job` (006), `recovery_job` (008)
dan `recovery_correction` (009), masing-masing dengan kode klaimnya sendiri.

### F811 · VERIFIED · Several plans need the next migration number

Rencana recovery otomatis menulis migrasi 010 untuk dirinya. I1, I2, riwayat bulanan kustomer dan
status worker juga memerlukan migrasi. Aturan yang diusulkan: nomor diberikan saat digabung,
bukan di plan. Angka 010 di rencana recovery dibaca sebagai "nomor bebas berikutnya".

### F812 · VERIFIED · No operational table keeps monthly quota-limit hits

Tabel operator hanya menyimpan status terakhir. `customer_month` hanya ada di skema latihan
`taskbot_db3` dan ditulis oleh `normalized_operator_store.py`, yang tidak operasional.
`customer_selection_preview.py` mencetak "Anomaly history is unavailable on the existing operator
tables." Penjualan terkonfirmasi per bulan bisa dihitung dari `public.taskbot_quota_receipts`
dikurangi penjualan yang dibatalkan. Kejadian "Max kuota reached" di bulan lalu hanya ada di file
laporan.

### F813 · VERIFIED · Error and warning text in the GUI misses the contrast minimum

`error_fg_color` dan `warn_fg_color` dipakai 11 kali di `db2_preview`, `edit`, `hold` dan `search`,
sedangkan `theme.rs` tidak pernah mengaturnya. Nilainya jadi bawaan egui. Rasio di kartu dan panel:

| Teks | Terang | Gelap |
| --- | --- | --- |
| Galat | 4,00 dan 3,63 | 3,60 dan 4,34 |
| Peringatan | 2,97 dan 2,70 | 6,29 dan 7,59 |

Warna status yang sudah ada lulus di semua tempat itu (paling rendah 4,89).

### F814 · VERIFIED · The primary button barely shows hover, press and focus in the light theme

`action::primary` memakai `.fill(theme::accent(false))`. Di egui 0.33.3 (`widgets/button.rs`), `fill`
hanya mengganti isi. Tepi dan ukuran tetap mengikuti keadaan dari `theme.rs`:

| Keadaan | Isi | Tepi terang | Tepi gelap | Ukuran |
| --- | --- | --- | --- | --- |
| Diam | `#3B6474` | 1 px `#9EA8B1` | 1 px `#5C6E7E` | normal |
| Hover | sama | 1,5 px `#3B6474`, sama dengan isi | 1,5 px `#7FAFC0` | tumbuh 1 px |
| Ditekan atau fokus keyboard | sama | 2 px `#3B6474`, sama dengan isi | 2 px `#7FAFC0` | tumbuh 1 px |

Jadi tombol **tidak** kehilangan semua keadaan. Di tema gelap, cincinnya terlihat (6,03:1 terhadap
kartu). Di tema terang, cincin itu berwarna sama dengan isi, sehingga yang terlihat hanya hilangnya
tepi abu-abu dan tumbuh 1 px. Fokus keyboard paling terdampak. Isi yang sama dipakai di tema gelap
dan hanya 2,24:1 terhadap kartunya. Ada 10 pemakaian, ditambah satu salinan di tombol Search. Dibaca
dari kode egui dan TaskBot, belum dilihat di layar.

### F815 · VERIFIED · Field edges are below 3:1 in both themes

Tepi field terang `#9EA8B1` memberi 2,42 di kartu dan 2,20 di panel. Tepi gelap `#5C6E7E` memberi
2,73 di kartu dan 3,29 di panel.

### F816 · VERIFIED · The palette plan leaves visible colour roles undefined

Tabel token di bagian 5 rencana palet tidak menyebut isi kontrol, isi hover, baris belang, tepi
popup, isi field dan teks galat. Hover dan popup sekarang memakai abu-abu bawaan egui.

## 7. Paket untuk poin 5

Status per permintaan owner:

| Permintaan | Yang sudah ada | Yang harus dibangun | Menunggu |
| --- | --- | --- | --- |
| Parity P6 | Perintah CLI | I1, rute, layar | Disetujui (Parity Q11). Wajib: I1 |
| Parity P4 | Data shadow per run | Tahap A, hanya baca | Disetujui (Parity Q8) |
| Parity I2, P10, P11 | Tidak ada | Semua | Disetujui (Parity Q14, Q17 sampai Q19, DEC-065). Wajib: I1 dan I2 |
| Pemeliharaan database dan sync ulang lewat API | Sama dengan P6 | Sama dengan P6 | Sama dengan P6 |
| Perluasan matriks API | 39 operasi | 18 operasi | Tidak ada |
| Rekap Reconciliation Phase 3, dalam satu run | Dibangun (DEC-077, DEC-094) | Tidak ada fitur baru. Gladi di toko dummy, lalu pilot DEC-060 | Gladi: tidak ada. Pilot: W09 |
| Recovery otomatis antar run (lingkup baru) | Rencana saja | Tahap 0, 1a, 1b, 1c, 2, 3 | Q8 untuk 1a, Q7 untuk 1c, Q5 dan Q6 untuk 2, Q10 untuk 3. Tahap 1b hanya mensyaratkan tesnya |
| Settlement: detail multipage | Lebih dari satu halaman selalu ditahan, dan itu aman | Pembaca halaman berikut | Q11, karena bentuk datanya belum pernah terlihat |
| Settlement: validasi stop dan restart | Banyak tes unit dan PostgreSQL untuk replay, restart dan tengah malam | Peta baris tabel crash ke tes, lalu tes yang kurang, termasuk penghentian proses nyata | Tidak ada |
| Aturan anomali dan riwayat bulanan | Aturan, dan skema latihan | Pencatatan, aturan antrean, daftar review, pengembalian oleh owner | Tidak ada. Database Q27 dijawab tidak pada 23 Desember |
| Tes tidak stabil dan urutan tes | F779 dan F808 selesai | F772, F791, F792, ukur ulang F755 | Tidak ada |

### Phase 3 Rekap: dua lingkup yang berbeda

**Di dalam satu run, disetujui DEC-060 dan DEC-077.** Operator lanjut ke kustomer berikutnya setelah
hold tersimpan, dalam tiga keadaan:

1. konfirmasi habis waktu, dan toko masih sehat (DEC-077);
2. penjualan percobaan pertama selesai, tetapi halaman struknya tidak muncul tepat waktu (DEC-075);
3. sesi hilang, dengan satu login ulang per run (DEC-094).

Hasil tidak pasti yang lain tetap menghentikan operator pada kejadian pertama. Itu keputusan DEC-077,
bukan cacat. Yang tersisa:

- gladi di toko dummy lewat harness: berhenti pada hold kedua, stop dari owner, lalu restart. Aturan
  hold beruntun, puzzle gagal dan stop sudah punya tes kontrak, tetapi belum ada kasus harness;
- pilot terawasi DEC-060, setelah settlement otomatis terbukti pada penjualan tertahan nyata (W09).

**Antar run, lingkup baru.** DEC-060 hanya mengizinkan run yang sama melanjutkan dengan hold miliknya.
Memulai run berikutnya, login untuk recovery, atau melewati kustomer tertahan dari run lama
memerlukan persetujuan baru: Rekap pilot Q5 sampai Q10. Rancangannya ada di
[rencana recovery otomatis](../plans/2026-12-22-plan-automatic-recovery.md).

### Dependensi wajib

Hanya yang disyaratkan rencana yang sudah disetujui atau oleh data.

| Paket | Wajib lebih dulu | Alasan |
| --- | --- | --- |
| P6 | I1 | Rencana paritas menetapkan satu tabel job tahan restart |
| P10, P11 | I1 dan I2 | Job login toko, dan frasa sandi owner (Parity Q14) |
| Recovery 1a | Q8 | Mengubah kapan recovery boleh berjalan |
| Recovery 1c, 2, 3 | Tahap sebelumnya, dan Q7, Q5 dengan Q6, Q10 | Gerbang di rencananya |
| Detail multipage | Q11 | Bentuk datanya belum diketahui |
| Aturan anomali aktif | Pencatatan dan tiga bulan lengkap | Aturan Database Q16 |
| Rilis #26 dan pilot DEC-060 | W09 | Gerbang owner di rencana settlement |

Tidak ada paket yang wajib menunggu R11 sampai R16.

### Urutan yang disarankan

```text
Gelombang 1 (tidak saling menunggu)
  W17 tes stabil · W18 matriks 18 operasi · pencatatan riwayat bulanan
  P4 tahap A · gladi dan peta crash settlement · recovery tahap 0 (tes merah) · T0 GUI
Gelombang 2
  I1 ──> P6          recovery 1a (setelah Q8) ──> 1b
Gelombang 3
  I2 ──> P10 ──> P11
Gelombang 4 (menunggu bukti atau waktu)
  recovery 1c ──> 2 ──> 3 · detail multipage · aturan anomali aktif · pilot DEC-060
```

- **W17 lebih dulu** supaya paket lain punya suite yang bisa dipercaya.
- **W18 lebih dulu** supaya rute baru langsung masuk matriks.
- **Bila Structure Q38 dijawab ya**, sisipkan R14a di awal gelombang 2 dan R12 sebelum P10. Bila
  belum dijawab, jangan menunggu.
- Paket yang menyentuh `api_worker.py` (I1, recovery 1a, P10, P11, dan R14a bila disetujui) digabung
  **bergantian**.

### Pertanyaan material

Hanya pertanyaan yang mengubah pekerjaan. Teks lengkap dan saran ada di
[register Q&A](../plans/2026-11-26-plan-owner-questions-and-answers.md).

| Pertanyaan | Menahan | Bila belum dijawab |
| --- | --- | --- |
| [Rekap pilot Q8](../plans/2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q8--recovery-saat-operator-punya-run-antre) | Recovery 1a | Tes merah tetap dibuat, perbaikannya tidak digabung |
| [Structure Q38](../plans/2026-11-26-plan-owner-questions-and-answers.md#structure-q38--revised-scope-of-r11-to-r16) (baru) | Hanya R11 sampai R14 | Semua paket poin 5 tetap berjalan dengan modul yang sekarang |
| [Database Q27](../plans/2026-11-26-plan-owner-questions-and-answers.md#database-q27--pengisian-mundur-riwayat-bulanan-sebelum-arsip-1-januari) (baru) | Pengisian mundur | **Dijawab tidak pada 23 Desember** (DEC-101). Pencatatan dimulai tanpa riwayat lama. Aturan paling cepat aktif 1 April 2027 |
| [Rekap pilot Q11](../plans/2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q11--bukti-detail-rekap-lebih-dari-satu-halaman) (baru) | Detail multipage | Tetap ditahan untuk ditinjau. Aman |
| [Rekap pilot Q7](../plans/2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q7--login-otomatis-khusus-untuk-recovery), Q5, Q6, Q10 | Recovery 1c, 2 dan 3 | Tahap itu tidak dimulai |
| [GUI Q8](../plans/2026-11-26-plan-owner-questions-and-answers.md#gui-q8--arti-persetujuan-heartbeat) dan [GUI Q9](../plans/2026-11-26-plan-owner-questions-and-answers.md#gui-q9--tutup-versi-web) (baru) | Heartbeat, versi web | Tidak menahan poin 5 |

Koordinator sudah menanyakan Rekap pilot Q8 dan bukti multipage (Q11) kepada owner pada 22 Desember.
Status 24 Desember: Q8 dijawab ya, dan untuk Q11 owner belum punya contoh.

## 8. Bukti dan batas

Hasil pemeriksaan dokumen ada di
[handoff 22 Desember, bagian 10](../handoff/2026-12-22-handoff.md#10-bukti-audit-lintas-plan).

- Cacat GUI dan jalan buntu antrean dibaca dari kode. Keduanya belum direproduksi saat berjalan.
- Isi `reports/`, instalasi owner dan status GitHub tidak dilihat.
- Peta tabel crash ke tes belum dibuat. Yang dicek hanya nama tesnya.
