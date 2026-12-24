# Mengaktifkan Recovery pada instalasi TaskBot yang sudah ada

Gunakan akun Windows yang biasa menjalankan TaskBot agar jurnal lokalnya sama.
Siapkan akses pemilik skema PostgreSQL dan folder backup privat di luar repo.
Jalankan langkah ini sendiri di PC instalasi. Jangan kirim kredensial, file
konfigurasi, hasil dump atau detail kustomer ke chat.

## 1. Pastikan tidak ada pekerjaan aktif

1. Hentikan pengajuan run. Cek Dashboard, Runs dan Deduplication. Tunggu
   hingga pekerjaan selesai. Jangan membatalkan atau memaksa penjualan berhenti.
   Jika ada pekerjaan yang macet, periksa dahulu dengan operator terkait.
2. Tutup GUI. Hentikan API dan worker dengan Ctrl+C pada konsol peluncurnya.
   Tunggu sampai proses selesai. Pastikan CLI dan worker di PC lain juga berhenti.
   Pertahankan kondisi ini hingga selesai verifikasi database.
3. Cadangkan jurnal lokal dan laporan ke lokasi privat sesuai prosedur Anda.
   Backup PostgreSQL pada langkah 3 hanya mencakup database.

## 2. Periksa target tanpa menulis

Buka PowerShell di folder TaskBot yang sudah diperbarui. Gunakan klien
PostgreSQL yang sesuai dengan versi server. Contoh ini menggunakan versi 18.
Gunakan nama database biasa dan IP server yang sudah Anda cocokkan dengan
instalasi. Gunakan login pemilik tabel `taskbot_app.run`. Masukkan nama role
API dan worker yang sudah dipakai instalasi. PostgreSQL dapat meminta password
secara interaktif. Gunakan passfile bila tersedia.

```powershell
$ErrorActionPreference = 'Stop'
$backupReady = $false
$bin = 'C:\Program Files\PostgreSQL\18\bin'
$serverIP = Read-Host 'IP PostgreSQL yang sudah diverifikasi'
$port = [int](Read-Host 'Port PostgreSQL')
$db = Read-Host 'DB_NAME'
$owner = Read-Host 'Pemilik tabel taskbot_app.run'
$apiRole = Read-Host 'DB_API_USER'
$writerRole = Read-Host 'DB_USER'
if ($db -notmatch '^[A-Za-z0-9_-]+$' -or $port -lt 1 -or $port -gt 65535) {
    throw 'Periksa nama database dan port'
}
$null = [ipaddress]::Parse($serverIP)
$target = @('-h', $serverIP, '-p', "$port", '-U', $owner, '-d', $db)
$checks = @('-X', '-v', "expected_db=$db", '-v', "expected_address=$serverIP",
    '-v', "expected_port=$port", '-v', "api_role=$apiRole", '-v', "writer_role=$writerRole")
$sql = '.\db_query\maintenance\activate-recovery.sql'
& "$bin\psql.exe" @target @checks -f $sql
if ($LASTEXITCODE -ne 0) { throw 'Preflight gagal. Jangan lanjut.' }
```

Harus muncul `Preflight OK`. Huruf `t` berarti objek sudah ada dan `f`
berarti belum. [Skrip psql](../../db_query/maintenance/activate-recovery.sql)
memeriksa koneksi, pemilik, hak dasar role, antrean, `fsync`, penyimpanan
bukti kuota, serta keberadaan tabel dan fungsi grant. Skrip tidak menambah
hak di skema `public`. Periksa kembali nilai yang dimasukkan terhadap konfigurasi
instalasi. Skrip tidak mengetahui target yang Anda maksud bila Anda salah
memasukkannya. Jangan lanjut jika ada perbedaan, termasuk saat memakai proxy.
Skrip mengasumsikan skema 004 dengan kolom 005 dan deduplikasi 006 sudah ada.
Jika gagal, tinjau pesan PostgreSQL bersama pengelola database.

## 3. Backup dan terapkan migrasi

Di sesi PowerShell yang sama, pilih folder privat yang sudah ada.
Simpan dump di luar checkout dan folder sinkronisasi publik.
`pg_restore` di bawah membaca seluruh arsip tanpa menyentuh database, jadi berkas
yang terpotong ditolak. Itu belum membuktikan restore, jadi periksa juga prosedur
restore Anda.

```powershell
$backupReady = $false
$vault = Read-Host 'Folder backup privat di luar repo'
if (!(Test-Path -LiteralPath $vault -PathType Container)) { throw 'Folder tidak ditemukan' }
$dump = Join-Path $vault ("taskbot-before-recovery-" + [guid]::NewGuid() + ".dump")
& "$bin\pg_dump.exe" @target -Fc -f $dump
if ($LASTEXITCODE -ne 0) { throw 'Backup gagal. Jangan lanjut.' }
& "$bin\pg_restore.exe" --file=NUL $dump
if ($LASTEXITCODE -ne 0) { throw 'Arsip tidak terbaca. Jangan lanjut.' }
$backupReady = $true
```

Setelah backup terverifikasi, lanjutkan di sesi yang sama.

```powershell
if (!$backupReady -or !(Test-Path -LiteralPath $dump -PathType Leaf)) {
    throw 'Backup belum terverifikasi'
}
& "$bin\psql.exe" @target @checks -v apply_after_backup=yes -f $sql
if ($LASTEXITCODE -ne 0) { throw 'Jangan jalankan backend. Periksa hasil migrasi.' }
```

Tunggu `Recovery schema and grants OK.` Skrip mengulang preflight,
menerapkan [007](../../db_query/migrations/007-rekap-settlement.sql) dan
[008](../../db_query/migrations/008-recovery-actions.sql) jika belum ada,
lalu memberikan dan memeriksa hak masing-masing role. Setiap migrasi
melakukan commit sendiri. Jika ada kegagalan, biarkan backend berhenti.
Ulangi langkah 2 untuk melihat posisi terakhir. Setelah penyebabnya ditangani,
simpan backup awal dan ulangi langkah 3. Jangan jalankan
skrip undo, menghapus jurnal atau mengedit status antrean secara manual.

## 4. Aktifkan API dan worker

Di konfigurasi lokal yang dipakai bersama oleh kedua proses, simpan salinan
privat konfigurasi sebelumnya. Perbarui nilai berikut. Hindari entri ganda
dan periksa apakah variabel proses menimpa file konfigurasi.

```dotenv
TASKBOT_API_RECOVERY_ACTIONS=1
TASKBOT_QUOTA_DEFERRED_EVENTS=1
TASKBOT_REKAP_SHADOW=1
TASKBOT_REKAP_API_ORIGIN=https://<host API data toko>
TASKBOT_REKAP_SETTLEMENT=1
TASKBOT_REKAP_NO_SALE=0
```

`TASKBOT_REKAP_API_ORIGIN` adalah origin HTTPS persis tempat halaman toko membaca
data penjualannya: `https://` dan host dalam huruf kecil, tanpa path, garis miring,
query atau kredensial. Tanpa nilai yang valid, pembacaan Rekap dan settlement
menolak sebelum ada permintaan, dan penjualan tetap berjalan seperti biasa.

Gunakan batas pencocokan yang disetujui, yaitu `TASKBOT_REKAP_SKEW=5`
dan `TASKBOT_REKAP_WINDOW_SECONDS=300` atau nilai default keduanya.
Jangan mengubah pengaturan penjualan, identitas operator atau URL toko.
`TASKBOT_REKAP_RECOVERY` adalah sakelar CLI terpisah untuk
[run yang sudah berhenti](how-to-use-taskbot.md#reconcile-a-stopped-run-with-rekap).

1. Mulai API saja dengan `uv run --locked api_server.py`. Buka GUI baru.
   Untuk build lokal, jalankan `.\gui\target\release\taskbot-gui.exe`.
   Jika biasanya membuka ZIP lama, arahkan pintasan ke executable baru.
2. Buka Dashboard. Pastikan API dan database sehat. Periksa header dan
   maskot. Jika dokumentasi API aktif, cek di `/v1/docs` bahwa operasi
   `confirmed`, `no-sale`, `drain` dan pembacaan status job tersedia.
   Periksa `GET /v1/rekap-holds` dengan otorisasi lokal. Harapkan
   `enabled: true`. Jangan mengirim POST untuk pengujian.
3. Pastikan antrean masih kosong sebelum memulai worker. Di konsol kedua,
   jalankan `uv run --locked api_worker.py` dengan akun dan konfigurasi
   yang sama. Pastikan Dashboard mengenali worker. Jangan menjalankan
   `taskbot_serve.py` bersamaan dengan kedua proses tadi.
4. Buka **Recovery → Refresh recovery → Review event** bila ada event.
   Detail API menampilkan `actions_enabled: true`. Aksi bergantung pada
   status event, hasil refresh dan apakah operator sedang aktif. Bila tidak
   ada event, cukup cek Dashboard dan daftar operasi API.
5. Ikuti [panduan keputusan](gui-user-guide.md#recovery-review).
   Cocokkan operator, nomor kustomer dan waktu struk. Jika ragu, pilih
   **Leave open**. Timeout atau pencarian kosong tidak membuktikan tidak
   ada penjualan. Jangan mengulang penjualan. Periksa status job hingga
   selesai. Bila `check_required`, tinjau kembali jurnal dan pengiriman.

Run berikutnya yang normal bisa mencocokkan penjualan tertahan dengan
bukti positif. Sesi kedaluwarsa atau dashboard yang rusak masih dapat
menghentikan operator. Mengaktifkan fitur tidak mengambil keputusan atas
dua kejadian lama. Jangan membuat transaksi untuk menguji fitur.

## Jika perlu kembali

Tunggu sampai job selesai. Hentikan kedua proses dengan aman. Untuk
menonaktifkan tombol, atur `TASKBOT_API_RECOVERY_ACTIONS=0` pada keduanya
dan mulai ulang. Biarkan skema, histori, jurnal dan pengaman penjualan
tertahan tetap ada. Jangan mematikan settlement selama masih ada hold.
Bila perlu, buka salinan GUI lama saat GUI baru tertutup. Versi lama
hanya dapat meninjau recovery. Restore database memerlukan keputusan
terpisah setelah memeriksa transaksi dan jurnal sejak waktu backup.
