# Rencana lanjutan GUI TaskBot

13 Desember 2026 · Usulan berdasarkan `0bf50e3`

**Status 14 Desember 2026.** Bagian 1 dan 2 selesai di `56ea297` dan `1cd7a70` atas permintaan
pemilik ([DEC-084](2026-11-23-decisions.md)). Lihat
[catatan implementasi](../activities/2026-12-14-gui-usability.md). Sisanya:

- **Pemindahan folder dan pemecahan `read_view.rs` (bagian 3) selesai** pada hari yang sama
  atas permintaan pemilik ([DEC-085](2026-11-23-decisions.md)). Lihat
  [catatan pemindahan](../activities/2026-12-14-gui-feature-folders.md).
- **Penanda alasan dari API (bagian 1 butir 2) tidak diperlukan.** GUI sudah menerima
  nilainya dan bisa membedakan nomor yang disamarkan dari nomor yang kosong atau tidak
  lengkap. Penanda itu mengubah kontrak tanpa menambah informasi.
- **Penyebab baris `Unavailable` di tangkapan layar pemilik belum diketahui.**
  GUI menjelaskan arti label itu, tetapi tidak menebak penyebabnya.

Teks di bawah adalah usulan asli.

Lanjutan [rencana monitoring](2026-12-12-plan-gui-live-monitor.md) dan
[panduan pengguna](../guides/gui-user-guide.md). Prioritas pertama adalah
menjelaskan hasil pencarian yang tidak bisa dibuka dan membantu operator
menentukan tindakan berikutnya. Migrasi struktur mengikuti perubahan per fitur.

## 1. Nomor kustomer yang tetap tertutup setelah Reveal

**Kondisi sekarang.** [Search](../../gui/src/features/search/transport.rs) menawarkan
reveal jika masking nonaktif dan setidaknya satu baris memiliki 16 digit ASCII.
[Validasi per baris](../../gui/src/features/customer/mod.rs) tetap berlaku. Reveal memeriksa
ulang versi pengaturan dan berlaku maksimal 10 detik. Baris yang tidak memenuhi
syarat kini bertuliskan **Unavailable**. Penyebab pada baris di tangkapan
layar belum terverifikasi. Kode status transaksi tidak menjelaskan kondisi nomor kustomer.

### Pekerjaan berikutnya

1. Telusuri alur dari sumber data ke API, deserialisasi, dan tampilan dengan
   data sintetis. Uji nilai kosong, format keliru, nilai tersamarkan, dan satu
   halaman yang berisi campuran nilai valid serta tidak tersedia.
2. Bedakan kondisi seluruh halaman (masking aktif, data kedaluwarsa, pemeriksaan
   gagal) dan kondisi per baris. Tampilkan jumlah yang dapat dibuka dan alasan
   singkat beserta tindakan yang tersedia. Bila penyebab tidak diketahui,
   pertahankan **Unavailable**. Pertimbangkan penanda opsional dari API hanya
   bila sumber dapat membedakan penyebab dengan pasti dan aman.
3. Gunakan tampilan bersama untuk Search, Queue, Daily list dan Run report.
   Pertahankan aturan akses dan durasi masing-masing. Jangan menebak digit,
   melonggarkan validasi atau menyimpan nomor mentah di log dan preferensi.

**Penerimaan.** Uji masking aktif dan nonaktif, pergantian versi pengaturan,
respons terlambat, batas waktu, refresh, pindah halaman, minimize, dan lock.
Pastikan setelah disembunyikan, nilai tidak muncul di layar maupun AccessKit.
Uji halaman tanpa satu pun nomor valid. Pengguna tetap mendapat penjelasan.

## 2. Prioritas pengalaman pengguna

| Urutan | Perbaikan | Kriteria penerimaan |
| --- | --- | --- |
| P1 | Customer Search dan tanggal | Tambahkan kalender WIB dengan input manual. Cegah rentang terbalik. Tampilkan filter aktif yang bisa dihapus satu per satu. **Reset all filters** membersihkan filter, nomor tempel dan hasil lama tanpa menjalankan pencarian. |
| P1 | Tindakan yang tidak tersedia | Jelaskan alasan dan langkah pemulihan di dekat tombol, termasuk batch tanpa item pending, data lama, dan submission yang belum pasti. Informasi dapat diakses dengan keyboard. |
| P1 | Dashboard | Dahulukan run aktif, progres per operator, masalah yang perlu ditinjau dan waktu pembaruan WIB. Bedakan belum diketahui, kosong dan terlambat. Buka detail dari ringkasan tanpa submit. |
| P2 | Tabel | Izinkan ubah lebar dan urutkan kolom yang relevan. Bedakan pengurutan satu halaman dari seluruh hasil. Pertahankan posisi antrean asli dan urutan eksekusi. |
| P2 | Istilah dan navigasi | Jelaskan DB2, Rekap, Recovery dan status teknis melalui bantuan singkat yang dapat difokuskan. Kelompokkan menu menjadi operasi, data pelanggan dan administrasi. Uji urutan Tab dan sidebar ringkas. |
| P2 | Latar | Sediakan pilihan doodle mati, redup dan standar. Uji kedua tema dengan tabel padat dan pesan peringatan. |

### P1 · Runs — modal Review live run

Usulan 14 Desember 2026 untuk [panel dan show_review](../../gui/src/features/run_queue/view.rs).
Saat ini peringatan transaksi, pengaturan dan daftar operator tampil sebagai
deretan teks dengan bobot hampir sama. Kedua tombol juga terlihat serupa.

- Dahulukan peringatan transaksi nyata dan tujuan toko. Pertahankan keterangan
  bahwa worker membaca ulang pengaturan toko saat mulai.
- Pisahkan ringkasan label dan nilai dari daftar operator. Tampilkan mode,
  batas item (termasuk **All**), area dan prioritas hari pertama sesuai mode.
  Untuk batch, tampilkan jumlah pending per batch. Tetap lindungi nomor kustomer.
- Tonjolkan operator yang perlu ditinjau dan petunjuk pemeriksaan Rekap.
  Jika inventaris recovery belum lengkap, beri label jumlah sementara.
  Jangan menyimpulkan aman dari angka nol pada data parsial.
- Beri ruang dalam yang cukup, bungkus alamat panjang dan batasi tinggi isi
  yang dapat digulir. Pertahankan **Dismiss** dan **Start live run** di bagian
  bawah yang selalu terlihat. Bedakan keduanya lewat teks dan gaya tombol.
  Fokus awal pada **Dismiss** untuk menghindari konfirmasi tanpa sengaja.

**Penerimaan.** Uji satu dan banyak operator, alamat panjang, recovery parsial,
jendela pendek, navigasi Tab dan kedua tema. Esc, penutupan modal dan
**Dismiss** tidak mengirim run. Hanya konfirmasi eksplisit yang valid dapat
mengirim permintaan. Pertahankan pemeriksaan izin dan pencegahan submit ganda.

### P1 · Runs — informasi utama di atas tabel

Usulan 14 Desember 2026 untuk memanfaatkan ruang kanan saat formulir terbuka.

- Pada layar lebar, letakkan formulir di kiri dan **Ringkasan pilihan** di
  kanan. Tampilkan jumlah operator terpilih atau pilihan otomatis oleh API,
  sumber pelanggan, batas item dan pengaturan yang relevan. Perbarui dari
  isian saat ini tanpa memanggil API pada setiap perubahan.
- Bedakan draf dari hasil pemeriksaan saat review. Tampilkan peringatan yang
  sudah diketahui, waktu pemeriksaan WIB dan status data. Jangan tampilkan
  angka perkiraan sebagai jumlah terverifikasi. Ringkasan tidak menggantikan
  modal konfirmasi.
- Gunakan latar solid di belakang informasi agar doodle tidak mengganggu.
  Kelompokkan filter riwayat tepat di atas tabel selebar halaman. Saat
  formulir ditutup, kembalikan ruang tersebut ke riwayat run.

**Penerimaan.** Uji pergantian mode, operator, area, batch dan batas item.
Ringkasan mengikuti draf tanpa menyisakan nilai dari mode sebelumnya. Pada
jendela sempit, susun formulir dan ringkasan secara vertikal tanpa memotong
tombol atau menutupi filter. Uji tema terang dan gelap serta skala Windows
100% dan 150%. Perubahan draf dan filter tidak memulai transaksi.

## 3. Struktur kode dan komponen bersama

**Temuan.** [lib.rs](../../gui/src/lib.rs) mendaftarkan sebagian besar modul
secara datar. Delapan modul tampilan menggunakan [tabel](../../gui/src/ui/components/table.rs).
[theme.rs](../../gui/src/ui/theme.rs) menyediakan kartu dan warna.
[view.rs](../../gui/src/ui/shell.rs) menangani kerangka aplikasi sekaligus tombol
primer dan indikator status. [read_view.rs](../../gui/src/features/runs/view.rs)
menangani Operators, Batches, Runs, Settings dan Help. Search sudah memiliki
model, tampilan, transport dan tes terpisah, tetapi filenya tersebar.

**Rekomendasi.** Kelompokkan berdasarkan fitur. Gunakan satu folder komponen
lintas halaman. Satu fitur dapat memiliki beberapa tampilan, misalnya daftar
dan detail Runs. Berikut contoh struktur yang diusulkan di `gui/src/`.

```text
app.rs
ui/
  shell.rs
  navigation.rs
  theme.rs
  components/
    table.rs
    pagination.rs
    status.rs
    number_visibility.rs
features/
  search/
    mod.rs
    view.rs
    transport.rs
    tests.rs
  batches/
  runs/
controller/
fixture/
```

1. Pindahkan komponen yang sudah digunakan bersama. Nyatakan alignment dalam
   definisi kolom agar perubahan judul atau bahasa tidak mengubah tata letak.
   Satukan tampilan pagination dan alasan tombol nonaktif. Biarkan perhitungan
   halaman, otorisasi, waktu reveal dan pengiriman aksi di fitur atau controller.
2. Gunakan Search sebagai percontohan. Pertahankan pemilih status di Search
   sampai ada pemakai kedua dengan kebutuhan yang sama. Komponen menerima
   data tampilan dan mengembalikan aksi tanpa memanggil API langsung.
3. Pisahkan isi `read_view.rs` satu halaman per perubahan. Mulai dari Batches
   dan Runs. Pertahankan pemeriksaan operator, batch, konfirmasi dan idempotensi.
   Hindari dua salinan logika untuk jalur dari daftar dan detail.

**Verifikasi tiap tahap.** Pisahkan perubahan perilaku dari pemindahan file.
Bandingkan nama dan jumlah tes sebelum dan sesudah, petakan perubahan jalur
modul, dan periksa referensi `#[path]`, fixture, serta feature flags.
Jalankan tes GUI dengan fixture di lingkungan terisolasi, format, Clippy dan
build rilis. Bandingkan render terang dan gelap di jendela sempit dan lebar,
termasuk keyboard, fokus, scroll dan data kosong. Tidak perlu transaksi nyata.
