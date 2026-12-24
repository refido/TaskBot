# Rencana recovery otomatis sebelum run berikutnya

**Status 24 Desember 2026.** Owner menutup login otomatis untuk recovery
([Q7](2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q7--login-otomatis-khusus-untuk-recovery), DEC-105): "Pertahankan recovery tanpa login otomatis dan fallback manual".

| Tahap | Keadaan |
| --- | --- |
| 0, 1a, 1b, dan bagian tahap 3 tanpa login | Sudah dibangun (DEC-096) |
| 1c, dan bagian tahap 3 yang login sendiri, termasuk saat idle | **Ditutup, tidak dibangun.** Teksnya di bawah adalah sejarah |
| 2 | Menunggu W09, lalu jawaban Q5 dan Q6. Bila disetujui, rancangannya ditulis ulang, karena syaratnya memakai tahap 1c |

Hold lama yang buktinya kurang tetap diputuskan owner di **Recovery**.
[Urutan sekarang](../handoff/2026-12-24-handoff.md#prioritas-berikutnya)

**Status 23 Desember 2026 (sejarah).** Tahap 0 (tes merah), 1a dan 1b sudah dibangun (DEC-096). Bagian
tahap 3 yang tidak memerlukan login juga berjalan: keputusan owner dan hasil yang sudah tercatat
diselesaikan bersamaan dengan penjualan operator lain. Tahap 1c, tahap 2 dan recovery yang login
sendiri belum dibangun dan menunggu Q5, Q6, Q7 dan Q10. Reservasi di database tidak dibangun,
karena lease yang dipegang sampai klaim tersimpan sudah cukup untuk 1a dan 1b. Tahap 1c tetap
memerlukannya. [Perubahan dan bukti](../activities/2026-12-23-recovery-lane.md)

Teks di bawah adalah usulan 22 Desember, dengan dasar `forge` lokal pada `485c1c4`. Dokumen ini
tidak menyetujui apa pun atas nama owner.
Rangkuman pekerjaan hari ini ada di [handoff 22 Desember](../handoff/2026-12-22-handoff.md).

Usulan yang direncanakan:

1. **Tahap 1.** Event tertunda dari run lama dipulihkan otomatis sebelum run berikutnya.
2. **Tahap 2.** Bila masih ada yang belum terbukti, operator tetap boleh lanjut. Hanya
   kustomer yang tertahan yang diblokir.
3. **Tahap 3.** Recovery berjalan paralel di latar belakang, hanya setelah keamanan sesi toko
   terbukti. Pemeriksaan manual menjadi jalan terakhir.

Istilah: **event** adalah catatan satu percobaan jual di jurnal kuota lokal. **Hold** adalah
penjualan yang belum pasti, sehingga kustomernya tertahan. **Lease** adalah kunci eksklusif
jurnal satu operator, jadi hanya satu proses yang boleh menulis.

## 1. Ringkasan untuk keputusan

- Pemulihan otomatis hanya bisa membuktikan **penjualan terjadi**. Pencarian Rekap yang
  kosong tidak membuktikan penjualan tidak terjadi, jadi "tidak terjual" tetap keputusan
  owner (Rekap pilot Q6).
- Ada jalan buntu hari ini yang bisa diperbaiki tanpa menunggu bukti toko: run yang antre
  menunggu hold selesai, sedangkan recovery menolak bekerja selama ada run yang antre
  ([bagian 3](#3-jalan-buntu-antrean-dan-operator_busy)). Itu tahap 1a.
- Membangun dan menguji di toko dummy tidak menunggu bukti toko. Pilot terawasi menghasilkan
  bukti itu, dan hanya **rollout** yang menunggunya. Belum ada catatan satu pun hold nyata yang
  dicocokkan otomatis, dan F806 (ID baris berubah) masih hipotesis.
- Satu akun toko hanya punya satu sesi, dan login kedua mengeluarkan yang pertama (laporan
  owner, DEC-056). Karena itu recovery tidak pernah login untuk operator yang sedang berjualan.

| Tahap | Isi | Syarat pilot terawasi | Syarat rollout |
| --- | --- | --- | --- |
| 0 | Catat kode dan jumlah dari run normal, tulis tes merah | Tidak ada | Tidak ada |
| 1a | Recovery manual dan run antre tidak saling mengunci | Tes A dan G lulus, [Q8](2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q8--recovery-saat-operator-punya-run-antre) ya | Satu keputusan manual berhasil saat run antre |
| 1b | Keputusan yang sudah tersimpan diselesaikan tanpa login | Tes B lulus | Tidak ada selisih kuota pada pilot |
| 1c · **ditutup** (DEC-105) | Rekap dibaca otomatis sebelum run berikutnya | Tes C dan G lulus, [Q7](2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q7--login-otomatis-khusus-untuk-recovery) ya. Pilot hanya **mengamati** | [Gerbang pengamatan](#gerbang-pengamatan-tahap-1c) terpenuhi |
| 2 · **perlu ditulis ulang** | Lanjut dengan kustomer tertahan saja yang diblokir | Tes D lulus, 1c sudah rollout, [Q5](2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q5--start-a-new-run-while-a-hold-is-open) ya dan [Q6](2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q6--hold-limits-and-automatic-no-sale) dijawab | Pilot tahap 2 lulus |
| 3 · bagian login **ditutup** (DEC-105) | Recovery paralel dan recovery saat idle | Tes E dan G lulus di toko dummy, [Q10](2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q10--recovery-paralel-dan-recovery-saat-idle) ya | Bukti sesi dari pilot dua akun |

## 2. Keadaan kode sekarang

Dibaca dari kode pada `485c1c4`. Bagian ini fakta, bukan usulan.

### Yang sudah otomatis

- **Di akhir run yang sama.** `RunSettlement.settle` memeriksa hold milik run itu di sesi toko
  yang masih terbuka, tanpa login. Kegagalan baca yang sementara diulang sekali (F807).
  [rekap_in_run.py](../../src/business_workflow/operator_run/rekap_in_run.py)
- **Login ulang sekali.** Bila sesi toko hilang setelah penjualan yang tidak pasti, hold
  disimpan, lalu TaskBot login sekali dan melanjutkan ke kustomer berikutnya. Ini hanya berlaku
  dengan `TASKBOT_QUOTA_DEFERRED_EVENTS=1` (DEC-094).
- **Hasil yang sudah tercatat.** `prepare_delivery` mengirim event berstatus siap yang bukan
  hold saat run berikutnya dimulai. Run itu lalu berhenti sebelum berjualan dengan alasan
  `previous_quota_recovered`, dan owner harus membuat run lagi.
  [report_syncer.py](../../src/database/quota_delivery/report_syncer.py)

### Yang belum otomatis

- Tidak ada yang memeriksa hold dari run **lama** dengan sendirinya. Pilihannya keputusan
  manual di halaman **Recovery**, `recover_quota`, atau
  [rekap_reconcile.py](../../scripts/rekap_reconcile.py). Skrip terakhir hanya memproses satu
  run per panggilan, login baru, memakai akun dari konfigurasi lokal, dan bawaannya hanya
  simulasi.
- Satu hold menahan **seluruh operator**. Pagar itu ada di beberapa tempat, dirinci di
  [tahap 2](#tahap-2--lanjut-dengan-kustomer-tertahan-saja-yang-diblokir).
- Supervisor menjalankan satu kelompok run sampai selesai (`subprocess.call`). Selama itu tidak
  ada recovery untuk operator mana pun, termasuk yang sedang idle.
  [api_worker.py](../../api_worker.py)

## 3. Jalan buntu antrean dan `operator_busy`

**Selesai 23 Desember** (F820 dan F821). Bagian ini menjelaskan keadaan sebelumnya. Yang dibangun
berbeda dari tabel usulan di dua tempat: alasan run yang antre bernama `waiting_for_settlement`
atau `waiting_for_delivery`, dan lease yang dipegang proses lain tetap `journal_unavailable`.

1. API menerima run baru walaupun operator punya hold.
2. `claim_runs` melewati operator itu karena `journal_lease_free` menemukan event yang belum
   selesai. Run tetap `queued`.
3. Owner mengirim keputusan recovery. API menerimanya, karena pemeriksaannya hanya melihat run
   `running` (`active_operator_ids`).
4. Worker menolaknya, karena `has_open_run` juga menghitung run `queued`. `rekap_reconcile`
   menolak dengan sebab yang sama.
5. Hold tetap ada, jadi run tetap antre. Jalan keluarnya hanya membatalkan run yang antre.

Dua bentuk kelaparan lain ada di supervisor yang sama:

- Recovery hanya dilayani bila tidak ada run yang bisa diklaim. Antrean yang selalu terisi
  bisa menunda recovery terus-menerus.
- Keputusan manual yang menunggu lebih dari 10 menit ditolak (`queue_expired`). Satu kelompok
  run yang lama sudah cukup untuk melewati batas itu.

Selain itu, satu error tak terduga di `process_next_recovery` mematikan recovery sampai worker
dimulai ulang.

### Arti `operator_busy` sekarang dan usulannya

| Tempat | Sekarang | Usulan tahap 1a |
| --- | --- | --- |
| Pengajuan run multi-operator | Ada run `queued` atau `running` | Tetap |
| Keputusan recovery di worker | Ada run `queued` atau `running` | Hanya `running`. Run `queued` tidak menghalangi |
| Pratinjau koreksi di API | Hanya run `running` | Tetap, sehingga API dan worker memakai aturan yang sama |
| `rekap_reconcile` | Ada run `queued` atau `running` | Hanya `running`, dengan lease tetap wajib |
| Lease dipegang proses lain | Menjadi `journal_unavailable` | Alasan tersendiri, misalnya `operator_lease_held` |
| Run menunggu hold | Tetap `queued` tanpa alasan khusus | Alasan yang terlihat, misalnya `waiting_for_recovery` |

Mengganti `has_open_run` saja **tidak cukup**. Sekarang `claim_runs` membuka lease, melihat
jurnal, lalu melepasnya sebelum klaim disimpan, jadi pemeriksaan itu bukan reservasi. Proses lain
bisa mengambil lease di antaranya. Pelonggaran hanya boleh dibangun bersama aturan eksklusif di
bagian berikut.

### Aturan eksklusif per operator

Usulannya satu **reservasi** per operator di database aplikasi (perlu migrasi baru), ditambah lease
jurnal yang sudah ada. Reservasi mencatat jenis pekerjaan (`run`, `manual`, `recovery`), token
pemilik dan run yang terkait.

1. **Reservasi.** Satu transaksi mengunci baris operator, memastikan tidak ada run `running` dan
   tidak ada reservasi lain, lalu menyimpan reservasi. `claim_runs` memakai kunci dan pemeriksaan
   yang sama saat mengubah run menjadi `running`.
2. **Lease.** Pemilik reservasi mengambil lease jurnal dan memegangnya sampai tulisan terakhir.
   Bila gagal, reservasi dilepas dan tidak ada login. Tidak ada proses yang menunggu reservasi
   sambil memegang lease.
3. **Pemeriksaan ulang** sebelum login dan sebelum setiap tulisan
   ([daftarnya](#pemeriksaan-ulang-sebelum-login-dan-tulisan)).
4. **Pelepasan.** Reservasi dilepas setelah lease. Reservasi milik proses yang mati hanya dilepas
   supervisor setelah tanda terima membuktikan proses itu selesai, seperti run sekarang.

| Pelaku | Reservasi | Lease | Bila kalah |
| --- | --- | --- | --- |
| Klaim run | Wajib | Diambil proses anak sebelum login | Run tetap `queued` |
| Keputusan manual | Wajib | Wajib | Menunggu gilirannya, tidak ada perubahan |
| Recovery otomatis, berurutan atau paralel | Wajib | Wajib | Dilewati tanpa memakai jatah percobaan |
| `rekap_reconcile` | Wajib | Wajib | Keluar sebagai sibuk |
| `recover_quota` | Wajib bila database aplikasi ada | Wajib | Keluar tanpa perubahan |
| CLI `main.py` | Tidak punya, karena bisa berjalan tanpa database aplikasi | Wajib, sebelum login | Berhenti sebelum login |

CLI hanya terlihat lewat lease. Bila CLI mengambil lease setelah klaim, proses anak gagal sebelum
login. Item batch yang sudah diambil dilepas dan run dikembalikan ke `queued`, bukan dianggap gagal
berjualan.

### Pemeriksaan ulang sebelum login dan tulisan

| Yang diperiksa | Sebelum login | Sebelum setiap keputusan ditulis |
| --- | --- | --- |
| Token reservasi masih milik proses ini, dan lease masih dipegang | Ya | Ya |
| Tidak ada permintaan stop | Ya | Ya |
| Izin login masih berlaku ([di bawah](#izin-login-dan-pembatalan)) | Ya, sekaligus dipakai | Belum dicabut |
| ID operator, tabel tujuan, host dan nama database, status aktif | Ya | Ya |
| Versi kredensial, alamat toko dan versi setelan | Ya | Ya |
| Nama profil toko sama dengan yang tercatat di run asal | Setelah login | Ya |
| Kebijakan pencocokan yang disetujui dan sakelar saat proses dimulai | Ya | Ya |
| Status event, sidik jari bukti, run asal, hold dan keputusan tersimpan | Ya | Ya |

Satu perbedaan saja menghentikan pekerjaan. Bukti yang sudah dibaca dibuang, hold tetap, dan
alasannya dicatat (`evidence_changed`, `config_changed` atau `operator_changed`). Bukti juga dibuang
bila umurnya lebih dari 10 menit. Nama profil belum disimpan sekarang, jadi run harus mulai
mencatatnya secara lokal. Tanpa nama itu, recovery hanya boleh mengamati.

Memeriksa lalu menulis tidak boleh terpisah. Selama keputusan disimpan ke jurnal lokal, satu
transaksi database menahan baris reservasi, operator, setelan dan run, sehingga perubahan atau
pembatalan menunggu. Bila tujuan berubah setelah keputusan final tersimpan, langkah sisanya
ditunda dan operator ditahan untuk ditinjau.

Sakelar lingkungan dibaca saat proses dimulai. Mematikannya baru berlaku setelah proses recovery
dihentikan dan backend dimulai ulang.

### Izin login dan pembatalan

**Ditutup pada 24 Desember 2026 (DEC-105). Disimpan sebagai sejarah.**

- **Izin dari run antre.** Izin terikat pada satu run `queued`, satu operator dan versi kredensial
  serta setelannya. Izin dipakai sekali, dalam transaksi yang mengunci baris run dan memastikan
  statusnya masih `queued`, tepat sebelum kredensial dikirim. Pembatalan run mengunci baris yang
  sama, jadi hanya salah satunya yang menang.
- **Run dibatalkan sebelum izin dipakai:** tidak ada login.
- **Run dibatalkan sesudahnya:** satu login mungkin sudah terjadi. Pembacaan dihentikan pada
  pemeriksaan berikutnya, sesi ditutup, dan tidak ada keputusan baru yang ditulis.
- **Keputusan yang sudah tersimpan sebagai final** tetap diselesaikan tanpa login, supaya kuota,
  laporan dan batch tidak tertinggal setengah jalan.
- **Stop** mengikuti aturan yang sama, dalam batas waktu stop yang sudah ada.
- **Idle tanpa run antre** tidak punya izin dari run. Login hanya boleh dengan izin tetap dari owner:
  operator, jam dan tanggal berakhir disebut jelas, dan bisa dicabut kapan saja (Q10). Tanpa izin
  itu, operator idle hanya mendapat tahap 1b dan keputusan manual.

## 4. Rancangan per tahap

Semua nama sakelar, alasan dan angka di bagian ini adalah usulan.

### Tahap 0 · Pengamatan awal

1. Owner memeriksa bahwa backend berjalan dari `forge` terbaru dan `TASKBOT_REKAP_API_ORIGIN` terisi.
   Tanpa nilai itu, Rekap di toko HTTPS mencatat `unsupported_origin` dan tidak menyelesaikan
   hold apa pun.
2. Dari run terawasi berikutnya yang punya hold, catat kode dan jumlahnya saja:
   `transaction.hold_login`, `transaction.review_stop`, verdict settlement dan
   `search_report_id_changed`.
3. Bila `search_report_id_changed` muncul, F806 menguat. Perbaikan pencocokan lewat ID transaksi
   dirancang dan ditinjau terpisah. Tahap 1c tetap boleh mengamati, tetapi belum menerapkan.
4. Agen menulis tes merah untuk jalan buntu di bagian 3 memakai toko dummy dan database uji.

### Tahap 1 · Pulihkan event lama sebelum run berikutnya

**Persiapan opsional · modul giliran supervisor.** Audit 22 Desember mengusulkan memisahkan isi putaran
`supervise()` menjadi satu modul, tanpa mengubah perilaku
([R14a](2026-11-25-plan-project-structure.md#r11r16--revised-after-the-december-22-review)). Usulan itu
belum disetujui dan bukan syarat tahap 1a. Tanpa itu, urutan baru di bawah ditulis langsung di
`supervise()`.

**1a · Giliran yang adil.** Satu putaran supervisor memakai urutan tetap:

1. Satu keputusan manual owner, bila ada.
2. Paling banyak satu recovery otomatis untuk satu operator.
3. Klaim run seperti sekarang.

Recovery mendapat giliran di setiap putaran, dan penjualan tertunda paling lama satu recovery
yang waktunya dibatasi. Kegagalan satu pekerjaan hanya menutup pekerjaan itu. Batas tunggu 10
menit tetap berlaku. Memperpanjangnya adalah pilihan terpisah (Q9) dan tidak diperlukan untuk
tahap ini.

Satu akibat harus tertulis di layar konfirmasi. Keputusan "tidak terjual" mengembalikan
kustomer ke batch-nya bila statusnya mengizinkan (DEC-083). Bila run sudah antre, kustomer itu
bisa langsung dijual lagi oleh run tersebut.

**1b · Selesaikan yang sudah diputuskan.** Tanpa login: lanjutkan settlement final yang langkah
terakhirnya tertunda (`replay_pending`) dan kirim hasil yang sudah tercatat. Dilakukan sebelum
`prepare_runs`, supaya pemilihan kustomer sudah melihat kuota terbaru dan run tidak terbuang
sebagai `previous_quota_recovered`.

**1c · Baca Rekap otomatis. Ditutup pada 24 Desember 2026 (DEC-105), disimpan sebagai sejarah.** Berlaku bila operator punya run antre dan masih punya hold:

1. Supervisor memulai satu proses anak khusus recovery. Run tetap `queued`, dan item batch belum
   diambil.
2. Proses itu memegang reservasi dan lease, lalu menjalankan pemeriksaan ulang sebelum login.
3. Kredensial diambil dari database seperti run biasa. Login memakai `guarded_shop_session`,
   yang tidak punya komponen penjualan dan hanya mengizinkan pembacaan Rekap.
4. Hold dikelompokkan per run asal. Setiap keputusan memakai ID dan laporan **run asal**, bukan
   run yang sedang menunggu.
5. Setelah pemeriksaan ulang, bukti yang cocok diselesaikan sebagai terjual lewat
   `Settlement.settle`. Selain itu tetap hold.
6. Sesi ditutup, lease dilepas, hasil dicatat sebagai kode dan jumlah.
7. Bila tidak ada hold tersisa, run diklaim. Bila masih ada, run tetap menunggu dengan alasan
   yang terlihat, atau lanjut lewat tahap 2.

#### Gerbang pengamatan tahap 1c

**Ditutup pada 24 Desember 2026 (DEC-105). Disimpan sebagai sejarah.**

Pilot dimulai dalam **mode amati**: login dan pembacaan berjalan, verdict dicatat, tidak ada yang
diterapkan. Pilot ini yang menghasilkan bukti, jadi tidak memerlukan bukti live lebih dulu. Setelah
pengamatan selesai, owner memeriksa setiap hold di Rekap tanpa melihat verdict TaskBot, lalu
memutuskannya sendiri. Penerapan otomatis baru boleh setelah semuanya terpenuhi:

- paling sedikit 3 hold nyata diamati;
- paling sedikit **1 positif benar**: TaskBot menyebut terjual, dan pemeriksaan owner di Rekap
  menunjukkan penjualan yang sama;
- tidak ada satu pun ketidakcocokan, yaitu verdict terjual yang tidak dibenarkan owner.

Hasil "tetap hold" bukan ketidakcocokan, tetapi juga tidak dihitung sebagai positif. Hold hanya
berasal dari run normal. **Jangan pernah membuat atau mengulang penjualan untuk menguji.** Bila hold
belum cukup, tahap ini tetap mengamati.

Kode yang dipakai ulang: `Reconcile` beserta `Dependencies`-nya, `Settlement`, `check_days` dan
`ReportHistory`. Yang perlu diubah: `Reconcile` harus menerima beberapa run asal dalam satu sesi
dan akun dari database.

### Tahap 2 · Lanjut dengan kustomer tertahan saja yang diblokir

**Status 24 Desember 2026.** Rancangan ini bergantung pada tahap 1c, yang ditutup (DEC-105). Bila Q5
dijawab ya, syarat yang menyebut percobaan recovery otomatis harus diganti lebih dulu.

Saran di register untuk Q5 adalah belum: lihat dulu apakah pemeriksaan otomatis bisa mencocokkan
hold. Tahap ini disiapkan bila owner kemudian menjawab ya. Pagar per operator diganti pagar per
kustomer secara bersamaan di semua tempat berikut. Bila satu tempat terlewat, run gagal atau hold tercatat di run yang salah.

| Tempat | Perilaku sekarang | Perubahan yang diperlukan |
| --- | --- | --- |
| `journal_lease_free` | Satu hold membuat run tidak diklaim | Loloskan bila semua hold memenuhi syarat di bawah |
| `prepare_delivery` | Error bila ada event untuk ditinjau | Terima hold warisan yang memenuhi syarat |
| `require_resolved` di `select_customer_numbers` | Error bila ada hold | Sama |
| `require_exact_holds` di jurnal dan `_check_finalized_journal` | Hanya mengenal hold milik run ini | Tambahkan himpunan hold warisan yang dibekukan saat run mulai |
| `RunSettlement.settle` | Memproses semua event dari `list_deferred` dengan ID run ini | Batasi ke hold run ini, supaya hold lama tidak tercatat di run yang salah |
| `review_count` dan `_settled_all` | Hold apa pun membuat run `needs_review` | Hitung hold milik run ini terpisah dari warisan |
| `held_customer_numbers` | Memblokir kustomer yang punya hold, di semua operator | Tetap, dan menjadi pagar utama |

Syarat agar operator boleh lanjut. Satu saja tidak terpenuhi, operator tetap berhenti:

- `TASKBOT_QUOTA_DEFERRED_EVENTS=1`, `TASKBOT_REKAP_SETTLEMENT=1` dan migrasi 007 ada.
- Setiap event warisan punya nomor kustomer, waktu mulai dan operator yang sah, serta baris
  `rekap_hold` yang sudah diterbitkan. Hold yang hanya ada di jurnal, misalnya karena run
  terputus, belum memblokir operator lain, jadi operator ini menunggu.
- Tidak ada event berstatus `ready` yang menunggu dikirim, keputusan yang setengah jalan,
  atau jurnal yang tidak terbaca.
- Recovery tahap 1 sudah mencoba event itu untuk run yang menunggu ini, atau jatah event itu sudah
  habis.
- Hold warisan tidak lebih dari 2 per operator, sesuai batas dalam saran Q5. Total warisan dan baru
  tidak lebih dari 3, jadi run yang membawa 2 hold berhenti pada hold baru pertama.

Kustomer yang tertahan tetap diblokir di empat titik: saat item batch diambil, saat pemilihan
dari database, sebelum setiap kustomer, dan tepat sebelum klik jual.

### Tahap 3 · Recovery paralel di latar belakang

**Status 24 Desember 2026.** Bagian tanpa login sudah dibangun (DEC-096). Bagian yang login sendiri
ditutup (DEC-105). Teks di bawah adalah sejarah.

Supervisor harus berhenti menunggu satu proses anak sampai selesai, lalu memantau beberapa
proses sekaligus. Usulannya paling banyak **satu** proses recovery pada satu waktu, dan proses
itu ikut dihitung dalam batas akun bersamaan.

| Keadaan operator | Sekarang | Usulan |
| --- | --- | --- |
| Idle, tanpa run antre | Hanya keputusan manual | Recovery otomatis hanya dengan izin tetap owner dan jatahnya sendiri ([bagian 6](#6-bukti-yang-diterima-dan-batasnya)). Mati secara bawaan |
| Run antre, belum login | Recovery ditolak | Recovery dulu, lalu run (tahap 1) |
| Sedang berjualan | Lease terkunci | **Tidak pernah** login terpisah. Hold run itu diperiksa di akhir run, di sesi yang sama |
| Menunggu login ulang setelah hold | Satu login per run | Tidak ada recovery lain untuk akun itu |
| Operator lain sedang berjualan | Recovery menunggu semuanya selesai | Boleh paralel, karena akun, browser dan lease berbeda |
| CLI berjalan | Lease terkunci | Lewati, coba lagi nanti |
| Owner memakai akun itu di browser sendiri | TaskBot tidak bisa mendeteksinya | Login otomatis akan mengeluarkan owner. Karena itu perlu jam yang disepakati |

**Sebelum pilot**, dibuktikan di toko dummy yang menerapkan satu sesi per akun:

- recovery operator A tidak mengganggu penjualan operator B, dan tidak pernah ada dua sesi untuk
  akun yang sama;
- stop dan supervisor yang mati tidak meninggalkan proses recovery. Recovery memakai tanda terima
  proses dan batas waktu stop yang sama dengan run.

**Dari pilot terawasi, sebelum rollout:** pada run normal dengan dua akun, tidak ada
`shop_signed_out` pada operator yang berjualan selama recovery operator lain berjalan.

Tab Rekap tidak dibuka di tengah penjualan operator yang sama. Penjaga pembaca dipasang pada
seluruh context browser, dan perilakunya bersamaan dengan penjualan belum pernah diuji.

## 5. Pencegahan penjualan dan kuota ganda

Aturan yang tidak boleh berubah di semua tahap:

| Risiko | Penahan yang sudah ada | Tambahan yang diperlukan |
| --- | --- | --- |
| Kustomer tertahan dijual lagi | `rekap_hold`, pagar sebelum klik, dan `begin` menolak kustomer yang punya event tertunda | Tes keempat titik blokir dengan hold warisan |
| Kuota tertulis dua kali | ID event adalah kunci utama tanda terima kuota, dan keputusan final tidak bisa diganti | Tidak ada jalur tulis baru |
| Satu transaksi toko membuktikan dua event | Klaim transaksi dan aturan jumlah per kustomer per hari | Satu sesi recovery membandingkan semua buktinya lewat `screen` |
| Dua proses memproses operator yang sama | Lease jurnal, kunci supervisor dan tanda terima run | Reservasi per operator ([aturan](#aturan-eksklusif-per-operator)) |
| Keputusan memakai bukti yang sudah usang | Koreksi manual memeriksa ulang sidik jarinya | Pemeriksaan ulang yang sama untuk semua recovery |
| Recovery dan run memilih kustomer yang sama | `sold_since` melihat penjualan sejak run diklaim | Recovery selesai sebelum klaim dan `prepare_runs` |
| Recovery mengulang penjualan | Sesi recovery tidak membuat `TransactionProcessor` | Tes menghitung klik jual di toko dummy: harus nol |

## 6. Bukti yang diterima dan batasnya

**Otomatis hanya bila semuanya terpenuhi:** pencarian tepat menemukan satu transaksi, detailnya
cocok, waktunya di dalam percobaan, hari itu lengkap, jumlahnya sesuai aturan hitung, dan batas
baca sama dengan yang disetujui (5 dan 300 detik, DEC-088).

**Tetap hold dan pindah ke pemeriksaan manual, sebagai jalan terakhir:**

- pencarian kosong, ganda atau bertentangan, termasuk `search_report_id_changed`;
- run asal berjalan tanpa Rekap check, sehingga catatan klik tidak ada
  (`attempt_history_missing`);
- penjualan dari bulan sebelumnya (`month_boundary_unsupported`), atau jam PC bukan WIB;
- waktu mulai hilang, laporan asal hilang, atau run asal tidak dapat dipastikan;
- hari dengan lebih dari 100 baris Rekap;
- batas percobaan otomatis habis.

| Batas | Nilai | Status |
| --- | --- | --- |
| Waktu dan permintaan baca per sesi | 120 detik, 40 permintaan | Sudah ada |
| Percobaan untuk satu run yang menunggu | 1 | Usulan |
| Percobaan saat idle | 1 per jendela jam yang diizinkan | Usulan |
| Percobaan per operator | 3 per hari WIB, gabungan run antre dan idle | Usulan |
| Percobaan per event | 3 seumur event, lalu hanya manual | Usulan |
| Jarak antar percobaan | Paling sedikit 30 menit | Usulan |
| Jarak login recovery ke login run | Paling sedikit 120 detik, dicatat lintas proses | Usulan. Jeda 120 detik yang ada hanya berlaku di dalam satu proses |
| Umur event untuk percobaan otomatis | Bulan WIB yang sama | Mengikuti batas yang sudah ada |
| Batas hold per run | 2 beruntun atau 3 total | Sudah ada, menunggu jawaban Q6 |

Jatah disimpan di database dan berkurang saat izin login dipakai, bukan saat recovery berhasil.
Proses yang mati, worker yang dimulai ulang, atau run yang dibatalkan lalu diantrekan lagi tidak
mengembalikan jatah.

Log, API dan layar hanya memuat kode, jumlah, operator dan ID event. Nomor kustomer lengkap,
ID transaksi, alamat toko dan isi respons tidak pernah dicatat.

## 7. Sakelar dan rollback

| Sakelar usulan, bawaan `0` | Tahap | Bila dimatikan |
| --- | --- | --- |
| `TASKBOT_REKAP_AUTO_RECOVERY` (`0`, `observe`, `1`) | 1c | Hold lama kembali menunggu keputusan manual |
| `TASKBOT_REKAP_HELD_CONTINUATION` | 2 | Satu hold kembali menahan operator |
| `TASKBOT_REKAP_BACKGROUND_RECOVERY` | 3 | Recovery kembali berurutan |

Tahap 1a dan 1b memperbaiki urutan kerja, jadi tidak diberi sakelar. Rollback-nya kembali ke
revisi sebelumnya. Bagian paralel tanpa login yang sudah dibangun mengikuti
`TASKBOT_REKAP_SETTLEMENT`, dan syarat rollback-nya ada di
[catatan 23 Desember](../activities/2026-12-23-recovery-lane.md#rollback): tidak ada run aktif dan
semua penjualan tertahan sudah diputuskan. `TASKBOT_REKAP_BACKGROUND_RECOVERY` di atas hanya untuk
recovery yang login sendiri, yang belum dibangun.

1. Matikan dari tahap terbaru ke terlama. Tunggu proses recovery selesai, lalu mulai ulang
   backend.
2. Format jurnal tidak berubah. Kode lama yang menemukan hold warisan akan menahan operator,
   yaitu keadaan aman.
3. Reservasi, izin login dan jatah percobaan memerlukan migrasi baru. Nomornya nomor bebas berikutnya
   saat digabung, karena beberapa rencana lain juga memerlukannya
   ([F811](../activities/2026-12-22-plan-audit.md#f811--verified--several-plans-need-the-next-migration-number)).
   Undo-nya harus menolak bila
   ada reservasi aktif, dan tidak boleh menghapus hold.
4. Keputusan final yang sudah diterapkan **tidak dibatalkan otomatis atau massal**. Setiap
   keputusan yang diragukan diperiksa sendiri di Rekap, dan operatornya ditahan selama itu.

| Temuan owner di Rekap | Tindakan |
| --- | --- |
| Penjualan itu pasti tidak pernah terjadi, dan tidak ada penjualan sesudahnya | Owner boleh memakai [`void-sale`](../guides/how-to-use-taskbot.md#void-a-sale-the-shop-never-made). Perintah itu menampilkan pratinjau dan memeriksa [syaratnya](../activities/2026-12-09-recover-quota-void-sale.md#design) sendiri (DEC-076) |
| Kustomer punya penjualan yang lebih baru | **Berhenti.** Jangan membatalkan penjualan baru yang benar hanya untuk mencapai yang lama |
| Masih belum pasti, atau penjualan terjadi tetapi waktu atau transaksinya keliru | **Berhenti.** `void-sale` bukan alatnya. Catat dan tinjau per kasus |
| Penjualan dari bulan sebelumnya, atau `void-sale` menolak | **Berhenti.** Jangan mengubah database secara manual |

`void-sale` hanya memperbaiki kuota. Laporan, batch dan keputusan settlement tidak ikut berubah,
dan kustomer dapat ditawarkan lagi mulai hari berikutnya (F702).

Matikan segera bila terjadi salah satu: keputusan otomatis yang berbeda dari Rekap,
penjualan ganda, kustomer tertahan yang terbuka di halaman jual, atau `shop_signed_out` pada
operator yang berjualan saat recovery berjalan.

## 8. Tes penerimaan

Semua memakai toko dummy, database uji dan data sintetis. Setiap tes gagal dulu pada revisi
sebelumnya. Mutasi di kolom terakhir harus tertangkap.

| ID | Yang harus terbukti | Mutasi yang harus gagal |
| --- | --- | --- |
| A1 | Run antre dan hold: keputusan manual berhasil, lalu run yang sama berjalan tanpa dibatalkan | Kembalikan `has_open_run` di worker |
| A2 | Run `running`: keputusan ditolak dan tidak ada yang berubah | Hapus pemeriksaan `running` |
| A3 | Antrean yang selalu terisi: recovery tetap mendapat giliran, dan run lain tertunda paling lama satu recovery | Layani recovery hanya saat antrean kosong |
| A4 | Satu pekerjaan recovery gagal: pekerjaan berikutnya tetap dilayani | Matikan recovery setelah error |
| B1 | Proses mati di setiap langkah settlement: dilanjutkan tanpa login, kuota bertambah sekali | Ulangi keputusan dari awal |
| B2 | Hasil yang sudah tercatat dikirim sebelum pemilihan: run langsung berjualan dan tidak memilih kustomer itu | Kirim setelah `prepare_runs` |
| C1 | Hold dari dua run lama selesai dalam satu sesi, masing-masing di laporan dan run asalnya | Pakai ID run yang menunggu |
| C2 | Pencarian kosong, ganda, `search_report_id_changed`, sesi hilang, lintas bulan: tetap hold | Anggap kosong sebagai tidak terjual |
| C3 | Mode amati: verdict tercatat, jurnal, kuota, laporan dan batch tidak berubah | Terapkan keputusan di mode amati |
| C4 | Klik jual selama recovery nol, dan jeda login dipatuhi | Lewati penjaga atau jeda |
| D1 | Hold warisan diblokir di empat titik, pada mode batch dan database, juga untuk operator lain | Lepas satu titik blokir |
| D2 | Run dengan warisan selesai dengan status dari hasilnya sendiri, dan hold lama tetap di run asalnya | Proses semua `list_deferred` |
| D3 | Hold tanpa baris `rekap_hold`, dengan data rusak, atau lebih dari 2: operator tetap berhenti | Longgarkan satu syarat |
| D4 | Warisan 2 dan satu hold baru: berhenti sebelum kustomer berikutnya | Hitung hanya hold baru |
| E1 | Recovery operator A bersamaan dengan penjualan operator B: keduanya selesai | Tunggu proses anak satu per satu |
| E2 | Operator yang sedang berjualan tidak pernah mendapat login kedua | Hapus pemeriksaan sesi aktif |
| E3 | Stop, force dan supervisor mati: tidak ada proses tersisa dan tidak ada event hilang | Lepas tanda terima proses |
| G1 | Klaim run, keputusan manual, recovery, `rekap_reconcile` dan CLI dimulai bersamaan, di setiap urutan: tepat satu yang login, yang lain tidak mengubah apa pun | Periksa lease lalu lepaskan sebelum reservasi disimpan |
| G2 | Run dibatalkan sebelum izin dipakai: nol login. Dibatalkan sesudahnya: paling banyak satu login dan nol keputusan baru | Pakai izin tanpa mengunci baris run |
| G3 | Stop di setiap langkah: tidak ada keputusan baru, dan keputusan final yang tersimpan tetap bisa diselesaikan | Periksa stop hanya di awal |
| G4 | Tabel tujuan, status aktif, kredensial, alamat toko, setelan atau kebijakan berubah sebelum login dan sebelum tulisan: berhenti, hold tetap | Lewati salah satu pemeriksaan |
| G5 | Profil toko berbeda atau tidak terbaca: tidak ada keputusan | Anggap nama kosong sebagai cocok |
| G6 | Bukti usang, atau owner memutuskan event di antara baca dan tulis: bukti dibuang | Lepas kunci database sebelum keputusan disimpan |
| G7 | Proses mati setelah reservasi, setelah izin dan setelah login: reservasi hanya lepas setelah proses terbukti selesai, dan jatah tetap berkurang | Lepas reservasi berdasarkan waktu |
| G8 | Jatah habis lewat run yang dibatalkan dan diantrekan lagi, worker yang dimulai ulang, dan pergantian jendela idle: tidak ada login berikutnya | Hitung jatah di memori |
| G9 | Izin tetap berakhir atau dicabut: operator idle tidak login | Periksa izin hanya saat worker mulai |
| F1 | Semua sakelar `0`: perilaku tahap 1c, 2 dan 3 sama dengan sebelumnya, golden master lulus | Nyalakan satu sakelar secara bawaan |

Gerbang tiap tahap juga mencakup Ruff, mypy, suite penuh, file kontrak PostgreSQL masing-masing
di database baru, kasus harness settlement dan batch paralel, serta golden master.

**Pilot dan rollout oleh owner.** Agen tidak pernah menjalankannya, dan tidak ada penjualan yang
dibuat untuk pengujian.

| Tahap | Pilot terawasi | Bukti untuk rollout |
| --- | --- | --- |
| 1c | Mode amati pada hold dari run normal | [Gerbang pengamatan](#gerbang-pengamatan-tahap-1c) |
| 2 | Satu run kecil saat satu hold warisan memang ada | Kustomer itu tidak pernah dibuka, dan run lain selesai dengan statusnya sendiri |
| 3 | Dua akun pada run normal, satu recovery pada satu waktu | Tidak ada sesi penjualan yang keluar |

## 9. Pertanyaan owner

Pertanyaan, saran dan jawaban hanya ditulis di
[register Q&A](2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-questions). Tabel ini hanya menunjukkan apa yang ditahan setiap
pertanyaan.

| Pertanyaan | Status | Menahan |
| --- | --- | --- |
| [Q4](2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q4--continue-after-the-shop-signs-out) · Login ulang sekali di run yang sedang berjalan | Dijawab ya, sudah dibangun (DEC-094). Tidak mencakup login recovery | Tidak ada |
| [Q5](2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q5--start-a-new-run-while-a-hold-is-open) · Run baru saat hold masih terbuka | Terbuka | Pilot tahap 2 |
| [Q6](2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q6--hold-limits-and-automatic-no-sale) · Batas hold dan "tidak terjual" otomatis | Terbuka | Pilot tahap 2. "Tidak terjual" otomatis tidak ada di rencana ini |
| [Q7](2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q7--login-otomatis-khusus-untuk-recovery) · Login otomatis khusus baca untuk run antre | Dijawab pada 24 Desember: tanpa login otomatis (DEC-105) | Tidak ada. Tahap 1c ditutup |
| [Q8](2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q8--recovery-saat-operator-punya-run-antre) · Recovery saat operator punya run antre | Dijawab ya, sudah dibangun (DEC-096) | Tidak ada |
| [Q9](2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q9--masa-tunggu-keputusan-recovery) · Masa tunggu keputusan recovery | Terbuka, baru, opsional | Tidak ada. Tanpa jawaban, tetap 10 menit |
| [Q10](2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q10--recovery-paralel-dan-recovery-saat-idle) · Recovery paralel dan recovery saat idle | Belum dijawab terpisah | Tidak ada. Bagian tanpa login sudah dibangun, bagian login ditutup oleh Q7 |

## 10. Hubungan dengan rencana lain dan risiko

- [Settlement dan kelanjutan](2026-12-06-plan-rekap-settlement-continuation.md) tetap menjadi
  desain mesin settlement. Tahap 2 di sini memperluasnya: P6 hanya mengizinkan hold milik run
  yang sama, dan DEC-060 mensyaratkan settlement terbukti live lebih dulu.
- [Koreksi manual](2026-12-06-plan-manual-correction-and-logging.md) tetap menjadi jalan
  terakhir. RB8 di sana menetapkan 10 menit, yang berubah hanya bila Q9 dijawab ya.
- **Risiko terbesar:** bila F806 benar, tahap 1c hampir selalu berakhir dengan hold dan hanya
  menambah satu login. Karena itu penerapan menunggu positif benar dari mode amati.
- Jumlah login per akun naik. Batas toko untuk login tidak diketahui.
- Antara pemakaian izin dan pengiriman kredensial ada jeda yang tidak bisa dihapus. Pembatalan di
  jeda itu tetap menghasilkan satu login, tanpa keputusan baru.
- Aturan satu sesi per akun berasal dari laporan owner. Agen tidak pernah mengujinya di toko
  nyata.
- Hold warisan di hari yang sama ikut memengaruhi pemeriksaan kelengkapan hari untuk hold baru.
  Kasus itu harus masuk tes D2.
