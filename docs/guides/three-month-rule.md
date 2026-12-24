# Aturan tiga bulan: pasang, pakai, hentikan

Kustomer yang berstatus **Max kuota reached** di tiga bulan WIB berturut-turut tanpa satu
penjualan pun tidak lagi masuk antrean database. Mereka muncul di daftar terpisah, dan hanya
Anda yang mengembalikannya (Database Q16 dan Q23, DEC-097).

Aturan ini **mati sampai Anda memasang migrasi 010**. Tidak ada sakelar di `.env`. Jalankan
langkah ini sendiri di PC instalasi. Jangan kirim kredensial, isi `.env`, hasil dump atau nomor
kustomer ke chat.

## Kapan aturan mulai berlaku

| Migrasi dipasang | Bulan lengkap pertama | Kustomer pertama bisa tertahan |
| --- | --- | --- |
| Sebelum 1 Januari 2027 00.00 WIB | Januari 2027 | 1 April 2027 |
| Selama Januari 2027 | Februari 2027 | 1 Mei 2027 |

Hanya bulan yang tercatat sejak detik pertamanya yang dihitung. Bulan lalu tidak diisi mundur, sesuai
jawaban Anda di
[Database Q27](../plans/2026-11-26-plan-owner-questions-and-answers.md#database-q27--pengisian-mundur-riwayat-bulanan-sebelum-arsip-1-januari)
(DEC-101).

## Syarat sebelum memasang

- [ ] **Kode baru sudah terpasang** di semua tempat yang menulis ke database: API, worker, CLI dan
  GUI. Versi lama tidak mencatat riwayat, jadi jangan dipakai lagi setelah migrasi.
- [ ] **Tidak ada run aktif.** GUI, API, worker dan CLI berhenti.
- [ ] **Anda bisa masuk sebagai pemilik tabel `OPERATOR_1`** di PostgreSQL.
- [ ] **Nama tiga login sudah di tangan:** `DB_PREVIEW_USER`, `DB_API_USER` dan `DB_USER`. Ketiganya
  berbeda.
- [ ] **Ada folder backup privat** di luar repo.

## Pasang

Buka PowerShell di folder TaskBot yang sudah diperbarui.

**1. Isi target dan periksa.** Cocokkan jawabannya dengan instalasi Anda sebelum lanjut.

```powershell
$ErrorActionPreference = 'Stop'
$bin = 'C:\Program Files\PostgreSQL\18\bin'
$target = @('-h', (Read-Host 'DB_HOST'), '-p', (Read-Host 'DB_PORT'), '-d', (Read-Host 'DB_NAME'),
    '-U', (Read-Host 'Pemilik tabel OPERATOR_1'))
& "$bin\psql.exe" @target -X -c "SELECT current_database(), inet_server_addr(), inet_server_port(), (SELECT tableowner FROM pg_tables WHERE schemaname = 'public' AND tablename = 'OPERATOR_1') AS owner, to_regclass('public.taskbot_customer_months') AS already_installed"
```

`already_installed` harus kosong.

**2. Backup.** Jangan lanjut bila salah satu perintah gagal. Perintah kedua membaca seluruh arsip tanpa
menyentuh database, jadi berkas yang terpotong ditolak.

```powershell
$dump = Join-Path (Read-Host 'Folder backup privat') ("taskbot-before-010-" + (Get-Date -Format yyyyMMdd-HHmmss) + ".dump")
& "$bin\pg_dump.exe" @target -Fc -f $dump
if ($LASTEXITCODE -ne 0) { throw 'Backup gagal. Jangan lanjut.' }
& "$bin\pg_restore.exe" --file=NUL $dump
if ($LASTEXITCODE -ne 0) { throw 'Arsip tidak terbaca. Jangan lanjut.' }
```

**3. Pasang migrasi, lalu beri hak.** Migrasi berjalan utuh atau tidak sama sekali.

```powershell
$preview = Read-Host 'DB_PREVIEW_USER'; $api = Read-Host 'DB_API_USER'; $writer = Read-Host 'DB_USER'
& "$bin\psql.exe" @target -X -v ON_ERROR_STOP=1 -f .\db_query\migrations\010-customer-month-history.sql
if ($LASTEXITCODE -ne 0) { throw 'Migrasi gagal dan tidak mengubah apa pun.' }
& "$bin\psql.exe" @target -X -v ON_ERROR_STOP=1 -c "SELECT public.taskbot_grant_month_history('$preview', '$api', '$writer')"
if ($LASTEXITCODE -ne 0) { throw 'Hak belum diberikan. Perbaiki nama login, lalu ulangi perintah ini.' }
```

**4. Mulai TaskBot seperti biasa.** Buka **Queue preview → Owner review** dan pilih tiap operator.
Harus tertulis *Recording since …*. Antrean, penjualan dan kuota tidak berubah.

## Hak tiap login

| Login | Boleh | Tidak boleh |
| --- | --- | --- |
| `DB_PREVIEW_USER` | Membaca riwayat, waktu dan status penjualan | Menulis apa pun. Isi baris kustomer di tabel void tidak terlihat |
| `DB_API_USER` | Menambah satu keputusan pengembalian | Membaca riwayat, memilih waktu keputusan, mengubah atau menghapus keputusan |
| `DB_USER` | Mencatat bulan | Melihat atau menulis keputusan. Ini tidak berlaku bila `DB_USER` adalah superuser |
| Semua login | Membaca kapan pencatatan dimulai, dua baris tanpa data kustomer | Tabel lain |

## Kembalikan satu kustomer

1. Buka **Queue preview → Owner review** dan pilih operator.
2. Pilih **Review** di baris kustomer. Periksa nama, bulan dan transaksi terakhirnya.
3. Pilih **Return to queue**, atau **Keep waiting** untuk membiarkannya.

Kustomer itu bisa ditawarkan lagi mulai run berikutnya. Hitungannya mulai lagi dari bulan penuh
berikutnya. Bila datanya berubah setelah Anda melihatnya, TaskBot menolak dan meminta Anda memuat
ulang daftar.

Penjualan yang ditemukan belakangan di dalam bulan yang dihitung otomatis membatalkan tanda itu,
karena syarat "tanpa penjualan" tidak lagi terpenuhi. Penjualan sesudahnya tidak membatalkannya.

TaskBot tidak mengenali orangnya. Siapa pun yang memegang token API di PC ini bertindak sebagai
owner, jadi jaga token itu seperti kata sandi.

## Bila ada masalah

| Yang terlihat | Artinya | Lakukan |
| --- | --- | --- |
| *The monthly history is not installed on this database* | Migrasi 010 belum ada di database ini | Ikuti [Pasang](#pasang) |
| *The preview login cannot read the monthly history* | Hak login preview kurang | Ulangi perintah hak di langkah 3 |
| **Queue preview login unavailable**, atau run database gagal sebelum memilih kustomer | Haknya hilang setelah tiga bulan lengkap ada. TaskBot menolak antrean supaya kustomer yang menunggu Anda tidak ikut terjual | Ulangi perintah hak di langkah 3. Input manual tetap bisa dipakai |
| `sync-report` berhenti dengan *cannot be recorded in the monthly customer history* | Laporan itu berisi penjualan tanpa resi yang tidak bisa dicatat. Tidak ada baris yang tersimpan | Ulangi perintah hak di langkah 3, lalu sinkronkan laporan yang sama |
| `sync-report` menulis *Without the monthly history (migration 010)* | Migrasi 010 belum ada. Status tetap tersimpan, tetapi penjualan yang belum dikenal ditahan | Ikuti [Pasang](#pasang), lalu sinkronkan laporan yang sama |
| `sync-report` berhenti dengan *monthly customer history cannot be read* | Hak `DB_USER` pada riwayat kurang. Tidak ada baris yang tersimpan | Ulangi perintah hak di langkah 3, lalu sinkronkan laporan yang sama |
| `sync-report` berhenti dengan *no readable time* | Penjualan tanpa resi itu tidak punya waktu | Perbaiki `finished_at` di baris itu, lalu sinkronkan lagi |

## Hentikan, lanjutkan atau hapus

Lakukan sebagai pemilik tabel, saat tidak ada run aktif.

- **Hentikan aturan dan simpan riwayat.** Catat dulu `started_at` yang lama. Semua kustomer yang
  tertahan langsung kembali ke antrean.

  ```sql
  SELECT * FROM public.taskbot_month_recording;
  UPDATE public.taskbot_month_recording SET started_at = 'infinity';
  ```

- **Lanjutkan.** Isi kembali `started_at` yang lama. Kustomer yang dulu tertahan kembali tertahan.
  Bulan selama aturan berhenti tetap tidak diketahui dan tidak pernah dihitung.
- **Hitung ulang dari awal.** Isi `started_at` dengan `now()`. Semua bulan sebelumnya tidak
  dihitung lagi, dan kustomer yang tertahan kembali ke antrean. Pakai ini hanya bila riwayatnya
  tidak bisa dipercaya: setelah memakai versi TaskBot lama, atau setelah memulihkan backup dan
  laporan sesudah backup itu tidak bisa disinkronkan lagi.
- **Hapus.** [Skrip undo](../../db_query/migrations/010-customer-month-history.undo.sql) menolak
  selama masih ada riwayat atau keputusan. Riwayat yang dihapus tidak bisa dibuat lagi, jadi backup
  dulu. Menghentikan aturan hampir selalu cukup.

Kembali ke versi TaskBot lama aman untuk penjualan dan kuota, tetapi versi itu tidak mengenal
aturan ini: kustomer yang tertahan masuk antrean lagi, dan bulannya tidak tercatat.
