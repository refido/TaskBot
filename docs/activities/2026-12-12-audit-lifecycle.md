# Audit siklus hidup proses dan browser TaskBot

12 Desember 2026 · `forge` · `30447c91340f4826c28bd5ee871db3d334739767`

Prioritas pertama adalah menjaga kepemilikan run ketika supervisor berganti.
Jika supervisor lama berhenti sementara proses eksekusi masih bekerja,
supervisor baru dapat mengembalikan item aktif ke antrean dan mengubah status run.
Risiko ini juga berlaku ketika dua supervisor dimulai bersamaan dan salah satunya
sudah memiliki run aktif. Audit ini tidak membuktikan transaksi ganda.

| Prioritas usulan | Temuan | Dampak utama |
| --- | --- | --- |
| P1 | F743 | Pemulihan bisa mengambil alih run aktif |
| P1 | F744 | Launcher CLI bisa kehilangan kendali atas server atau proses eksekusi |
| P2 | F745 | Akun yang menunggu bisa membuka browser setelah permintaan berhenti |
| P2 | F746 | Kegagalan saat menghentikan backend GUI dapat melewati cleanup |
| P3 | F747 | Referensi WebSocket dapat menumpuk selama sesi shadow |

P1 menyangkut integritas run dan proses yang masih dapat bekerja tanpa pengawasan.
P2 menyangkut penghentian yang terlambat atau tidak tuntas. P3 memerlukan pengukuran.
VERIFIED mengacu pada perilaku kode atau simulasi yang disebutkan. PARTIAL berarti
dampak runtime masih memerlukan pembuktian.

## F743 · VERIFIED · Pemulihan memilih semua run aktif

[Supervisor](../../api_worker.py#L108) memanggil pemulihan tanpa daftar ID saat
startup. Setelah proses eksekusi selesai, [pemanggilan berikutnya](../../api_worker.py#L176)
dibatasi pada ID yang diklaim. [Kueri startup](../../src/database/app_store/run_store.py#L291)
memilih semua baris `running` dengan `FOR UPDATE`. Kunci itu melindungi perubahan
baris selama transaksi. Kueri tidak memeriksa apakah pelaksana masih hidup.

1. Supervisor A menyiapkan run dan proses anaknya mulai bekerja.
2. Supervisor B dimulai. [Pemulihan](../../src/controllers/run_execution.py#L280)
   melepas item run dan mencatat `needs_review` dengan alasan `worker_stopped_during_run`.
3. Anak A masih bisa memanggil [finalisasi](../../src/controllers/run_execution.py#L214)
   dengan data yang disiapkan sebelumnya. [UPDATE](../../src/database/app_store/run_store.py#L265)
   hanya mensyaratkan ID run sehingga hasil lama bisa menimpa status pemulihan.

**Saran.** Terapkan kepemilikan eksklusif sebelum pemulihan dan klaim.
Lindungi juga proses eksekusi yang bertahan setelah supervisor mati.
Validasi pemilik dan status di dalam transaksi sebelum mengubah laporan, item,
atau hasil akhir. Jika kepemilikan tidak jelas, tahan pekerjaan untuk pemeriksaan.

**Uji penerimaan.** Tahan A setelah persiapan, mulai B, lalu periksa status dan
item sebelum melepas A. Ulangi dengan supervisor A mati dan anak A masih hidup.
B tidak boleh melepas item aktif. Hasil dari pemilik lama harus ditolak setelah
alih kepemilikan. Gunakan database sintetis yang host dan namanya telah diverifikasi
terhadap daftar izin uji.

## F744 · VERIFIED · Startup CLI dapat melewati cleanup

[main](../../taskbot_serve.py#L25) membuat dua proses sebelum memasuki `try`.
Jika pembuatan worker gagal, server pertama tidak menerima permintaan berhenti.
Probe di bawah menghasilkan `server calls []`. Ini membuktikan tidak ada panggilan
cleanup pada objek tiruan. Keberadaan PID yatim di Windows belum diuji.

Pada jalur keluar normal atau kegagalan salah satu proses, launcher memanggil
`terminate()` pada anak langsung yang masih hidup. Setelah timeout 30 detik,
`kill()` tidak diikuti `wait()` kedua. [Supervisor](../../api_worker.py#L156)
menjalankan anak `--execute` melalui panggilan sinkron. CLI tidak meneruskan
stop file ke anak itu. Jika server gagal saat transaksi berjalan, keluarnya
supervisor saja belum membuktikan eksekutor, driver dan Firefox sudah berhenti.
Ctrl+C juga dapat diterima proses lain dalam konsol yang sama.

**Saran.** Daftarkan setiap proses segera setelah dibuat di dalam blok cleanup.
Gunakan penghentian kooperatif, batas waktu bersama, lalu verifikasi seluruh
pohon proses milik launcher sudah kosong. Tetap tangani anak lain bila satu
operasi cleanup gagal. [JobProcess.close](../../tests/harness/process_job.py#L305)
menunjukkan pola verifikasi khusus harness Windows. [API runner](../../tests/harness/api_runner.py#L36)
memakai helper itu. Launcher produksi memiliki jalur berbeda.

**Uji penerimaan.** Gagalkan spawn kedua, matikan server ketika anak sintetis
aktif, lalu paksa timeout. Pastikan port dilepas, semua keturunan milik launcher
keluar, proses pembanding tetap hidup dan run yang terputus tidak diputar ulang.

## F745 · VERIFIED · Stop diperiksa setelah login

[process_accounts](../../src/business_workflow/operator_run/process_account.py#L53)
menyerahkan semua akun ke executor. Batas thread membatasi jumlah yang aktif.
Probe dengan satu thread menghasilkan `1 False` lalu `2 True`. Callback kedua
tetap dipanggil saat event sudah aktif.

[Worker](../../api_worker.py#L335) meneruskan pemeriksaan stop file kepada runner.
[AccountRunner](../../src/business_workflow/operator_run/account_runner.py#L158)
membuka sesi dan memanggil [login](../../src/web_automation/browser_session/playwright_session.py#L188)
sebelum [loop pelanggan](../../src/business_workflow/customer_transaction/transaction_processor.py#L213)
memeriksa stop. Akun yang lolos persiapan dapat melakukan login tambahan.
Percobaan ulang pelanggan yang sedang diproses juga dapat memperpanjang shutdown.

**Saran dan uji.** Periksa stop sebelum persiapan akun dan sebelum membuka sesi.
Pertahankan hasil eksplisit bagi akun yang batal agar agregasi tidak menganggapnya
hilang. Dengan dua akun dan satu thread, kirim stop saat akun pertama berjalan.
Pastikan akun kedua tidak membuat browser, item tersisa terlacak, dan transaksi
yang sudah dikirim tetap melalui konfirmasi atau review.

## F746 · VERIFIED · Cleanup GUI bergantung pada stop file

[gui_main](../../taskbot_serve.py#L101) memanggil `stop_file.touch()` di awal
`finally`. Jika direktori kontrol hilang atau tidak bisa ditulis, pengecualian
melewati penantian anak, join pembaca dan penutupan handler log. Jika sinyal
berhasil tetapi satu anak macet, `process.wait()` tidak memiliki timeout lokal.

[Monitor GUI](../../gui/src/backend/mod.rs#L353) memulai timer hanya setelah berhasil
menulis stop. [Batas 180 detik](../../gui/src/backend/mod.rs#L24) dan
[force_tree](../../gui/src/backend/mod.rs#L438) berlaku saat monitor masih mengawasi
shutdown. Jika launcher sudah keluar, `tick` menandai `finished` berdasarkan
status anak langsung. Berkas itu sendiri tidak membuktikan pohon proses kosong.
[Putusnya kanal GUI](../../gui/src/backend/mod.rs#L232) memang membiarkan backend
mandiri tetap berjalan. Itu perilaku yang disengaja.

**Saran dan uji.** Pisahkan pengiriman sinyal, penantian berbatas waktu dan
penutupan log dengan cleanup yang tetap berjalan setelah error. Simulasikan
`touch` gagal serta anak yang mengabaikan stop. Pastikan kegagalan terlihat,
handler ditutup dan status selesai hanya diberikan setelah verifikasi proses.

**Pembaruan 21 Desember (W15).** Diperbaiki. Hanya launcher yang menulis `finished`, dan
GUI menampilkan stop tanpa berkas itu sebagai tidak terverifikasi.
[Catatan W15](2026-12-21-lifecycle-gui-shutdown.md#what-was-built)

## F747 · PARTIAL · Referensi socket bertahan selama sesi shadow

[Handler socket](../../src/web_automation/browser_session/playwright_session.py#L157)
menambahkan pasangan endpoint setiap koneksi sukses. Daftar dikosongkan ketika
`prepare_rekap_shadow` berhasil memasuki mode baca. Jalur keluar awal melewati
pengosongan. Sesi panjang dengan banyak reconnect dapat menyimpan pasangan lama.
Belum ada pengukuran memori atau bukti socket jaringan tetap terbuka setelah
context ditutup.

**Saran dan uji.** Pada shop loopback, bandingkan jumlah pasangan tersimpan,
socket aktif dan memori setelah reconnect berulang, perpindahan ke mode baca
dan teardown. Lepaskan referensi endpoint yang sudah berakhir bila penumpukan
terkonfirmasi. Pertahankan pemutusan socket aktif sebelum mode baca dan hindari
menutup route yang belum terhubung.

**Pembaruan 21 Desember (W15).** Pengukuran membuktikan penumpukan, lalu diperbaiki
([F795](2026-12-21-lifecycle-gui-shutdown.md#f795--verified--each-reconnect-left-a-closed-socket-pair-in-the-session)).

## Kontrol yang sudah ada

- **Browser.** [PlaywrightSession](../../src/web_automation/browser_session/playwright_session.py#L66)
  menangani kegagalan startup parsial dan keluar dari context manager.
  Cleanup mencoba menghentikan diagnostik, context, browser dan Playwright
  secara terpisah. Kegagalan biasa dicatat pada level debug dan tidak
  menghentikan langkah berikutnya. Ini belum membuktikan proses OS keluar.
- **Retry.** [Batas retry](../../src/business_workflow/customer_transaction/transaction_processor.py#L164)
  mengizinkan satu pemulihan sesi dan dua retry umum per pelanggan.
  [Restart setelah update](../../src/business_workflow/customer_transaction/transaction_processor.py#L440)
  memiliki batas tersendiri. [Penanda pengiriman](../../src/business_workflow/customer_transaction/transaction_processor.py#L527)
  dipasang sebelum klik. [Loop](../../src/business_workflow/customer_transaction/transaction_processor.py#L320)
  mengalihkan kegagalan setelah pengiriman ke penanganan transaksi terputus.
  Kegagalan puzzle memiliki penanganan terminal tersendiri. Konfirmasi berada
  di luar loop. Pertahankan batas ini saat menambahkan pemeriksaan stop.
- **Exception.** [Runner](../../src/business_workflow/operator_run/account_runner.py#L215)
  tetap mencoba sinkronisasi dan penutupan setelah kegagalan laporan.
  [Agregasi](../../main.py#L266) menandai hasil thread yang hilang sebagai gagal.
  [Supervisor](../../api_worker.py#L138) menunda penemuan job deduplikasi lima
  detik setelah timeout. Exception lain menonaktifkan deduplikasi selama umur
  supervisor tersebut. Periksa pesan `Deduplication paused` ketika antrean macet.
- **Stop API.** [Watcher](../../api_server.py#L85) meminta Uvicorn keluar
  ketika stop file muncul. [Supervisor](../../api_worker.py#L126) mengecek stop
  sebelum klaim dan saat jeda polling. Pengecekan tersebut tidak membatalkan
  pekerjaan yang sudah diserahkan ke executor.

## Reproduksi dan batas verifikasi

Audit sumber menggunakan graf kode, pembacaan langsung dan dua simulasi Python
standar di direktori sementara. Jalankan dari root revisi di atas dengan PowerShell.
Mock menggantikan pembuatan proses. Event hanya menguji penjadwalan callback.
Tidak ada aplikasi, database, browser, akun atau shop nyata yang dijalankan.
Suite penuh dan golden master tidak dijalankan karena perubahan hanya dokumentasi.
Frekuensi insiden, jumlah proses yatim dan pertumbuhan memori belum diukur.

```powershell
$dir = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid()))
try {
    Copy-Item taskbot_serve.py,src/business_workflow/operator_run/process_account.py $dir.FullName
    Push-Location $dir.FullName
    try {
@'
from unittest.mock import Mock, patch
from pathlib import Path
import runpy
launcher = runpy.run_path("taskbot_serve.py")
server = Mock()
server.poll.return_value = None
with patch("subprocess.Popen", side_effect=[server, OSError("synthetic")]):
    try:
        launcher["main"]()
    except OSError:
        print("server calls", server.mock_calls)

from threading import Event
run = runpy.run_path("process_account.py")["process_accounts"]
stop = Event()
def account(i):
    print(i, stop.is_set())
    stop.set()
    return str(i), True
run([1, 2], run_account=account, log=Mock(), max_concurrent_accounts=1)
'@ | python -I -S -B -
    } finally { Pop-Location }
} finally {
    Remove-Item -LiteralPath (Join-Path $dir.FullName 'taskbot_serve.py'),(Join-Path $dir.FullName 'process_account.py')
    [IO.Directory]::Delete($dir.FullName)
}
```

Keluaran yang diamati pada revisi audit

```text
server calls []
1 False
2 True
```
