# Rencana GUI untuk monitoring dan kontrol backend

12 Desember 2026 · Dasar `forge` pada `30447c9` · **Selesai dan sudah
digabung ke `forge`.** [Bukti pengujian](../activities/2026-12-12-gui-live-monitor.md)

## Tujuan dan batas

Pemilik dapat membuka GUI, menggunakan API yang sudah hidup dan memantau
operator tanpa membuka berkas laporan. Prioritas desain mengikuti
[DESIGN.md](../../DESIGN.md) untuk aplikasi operasional Windows. Pertahankan
batas akses, masking, konfirmasi transaksi, dan kontrak API yang ada.
Jangan membaca folder pelanggan dari GUI. Tidak ada perubahan pada proses
penjualan, retry transaksi, atau aturan settlement.

## Tahapan dan penerimaan

| Tahap | Perubahan | Bukti yang diperlukan |
| --- | --- | --- |
| 1. Tampilan | Terapkan tema terang dan gelap, panel navigasi berikon, ukuran responsif dan kartu metrik. Prioritaskan Dashboard dan Runs. | Uji keyboard, nama kontrol, layout lebar dan sempit, data kosong serta stale. |
| 2. Ringkasan | Gunakan ID run terbaru tiap operator untuk membuka detail dari Dashboard. Tempatkan ringkasan di atas detail saat aktif. | Watch membuka ID yang dipilih tanpa submit. Tampilkan waktu WIB, jumlah, persentase dari API dan kondisi data terlambat. |
| 3. Deteksi | Periksa origin loopback secara asinkron setiap lima detik saat tidak mengelola anak sendiri. Gunakan koneksi yang tersedia setelah unlock. | Listener yang sibuk mencegah spawn. Health tidak memberikan izin Stop atau kepastian worker hidup. |
| 4. Stop terverifikasi | Cocokkan identitas launcher lokal setelah autentikasi. Periksa antrean lalu run aktif, periksa ulang identitas dan minta konfirmasi. | Tanpa izin, direktori valid atau hasil pemeriksaan, jangan kirim stop. Menutup jendela kedua tidak menghentikan backend. |
| 5. Eskalasi | Setelah 180 detik, tawarkan Force stop hanya untuk grup privat launcher Windows baru dengan konfirmasi kedua. | Hanya launcher yang mengakhiri grupnya. Permintaan paksa tidak dianggap bukti sukses. Cek recovery dan Rekap sebelum mengulangi pekerjaan. |

## Sumber data live

- **Run API** memakai [pembaca summary](../../src/api/run_summary.py) dan
  [transport GUI](../../gui/src/read_transport.rs). Endpoint
  `GET /v1/runs/{run_id}/summary` membaca snapshot operator yang terhubung.
  Detail aktif yang terlihat sudah memiliki polling tiga detik dan ETag.
  Pertahankan pembacaan akhir, penundaan setelah error dan pemuatan daftar
  pelanggan hanya atas permintaan. Dashboard membaca status, bukan semua summary.
- **Run CLI** memakai tab **Started outside the API** jika server mengaktifkan
  `TASKBOT_API_STANDALONE_RUNS=1`. Hanya laporan checkout server yang tersedia.
  Polling normal 30 detik menjadi tiga detik ketika ada run aktif di halaman
  atau detail yang dipilih. Tampilan ini terbatas pada status dan hitungan.
- **Kesegaran** dibedakan melalui waktu permintaan dan waktu snapshot. Saat
  jendela diminimalkan, polling data run berhenti. Nilai yang belum ada
  ditampilkan sebagai tanda pisah atau keterangan, bukan angka nol buatan.

## Identitas dan pemulihan

[Launcher](../../taskbot_serve.py) memberikan stop file per sesi kepada API
dan supervisor. Di Windows, launcher baru bergabung dengan Job Object privat
sebelum memulai anak. [Daftar run](../../src/api/http/routes.py) mengembalikan
header `X-TaskBot-Launcher` hanya untuk permintaan identifikasi terautentikasi
dengan ID UUID v4 yang valid. Tidak ada lokasi berkas atau token di header.
[GUI](../../gui/src/backend/session.rs) membangun jalur dari direktori lokal
pengguna, menolak direktori selesai dan memisahkan sesi ketika origin atau
status login berubah. Pembacaan ulang tidak boleh mengirim tindakan otomatis.

Sesi lama, proses API langsung dan worker tanpa launcher yang terverifikasi
tetap dipantau melalui API. Penghentian dilakukan di launcher asal. Jangan
mengambil alih PID dari nomor port. CLI yang menjalankan `main.py` adalah
pekerjaan mandiri dan tidak ikut dihentikan lewat tombol backend.

## Rilis dan rollback

1. Uji dengan dua jendela dan shop sintetis sebelum pilot. Pastikan Stop dari
   jendela kedua tidak menyebabkan submit ulang dan aplikasi pembanding tetap hidup.
2. Tutup run dengan aman sebelum mengganti launcher. Jalankan versi Python
   dan GUI yang cocok untuk mendapatkan kontrol sesi. Jangan mulai supervisor
   kedua saat status pelaksana lama belum diketahui.
3. Untuk rollback, pulihkan GUI dan launcher sebelumnya setelah grup berhenti.
   Tidak ada migrasi database. [F743–F747](2026-12-12-plan-lifecycle.md)
   tetap memiliki kriteria penerimaan sendiri.
