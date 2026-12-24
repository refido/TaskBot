# Rencana warna GUI dari palet maskot

17 Desember 2026 · Usulan berdasarkan `700d04f` · K1–K4 masih rencana; maskot
v3 tanpa bintang sudah disetujui (K5) dan dipasang sebagai ikon jendela dan tanda
header ([catatan aktivitas](../activities/2026-12-17-gui-mascot-v3.md))

**Status 2026-12-22.** Semua angka di bagian 6 dan 7 cocok saat dihitung ulang, dan K5 sudah ada di
kode. Audit menemukan token yang belum ditentukan ([5.1](#51-token-yang-ditambahkan-audit-22-desember)),
tiga cacat yang sudah ada sekarang (tahap T0), dan T1 tidak perlu menunggu K1. K1 sampai K4 tetap
terbuka. [Audit](../activities/2026-12-22-plan-audit.md#5-review-gui-dan-palet-maskot-impeccable)

Pemilik bertanya apakah GUI TaskBot cocok memakai empat warna maskot: oranye
`#F4B776`, krem `#FBF6EC`, cokelat tua `#3B2E29` dan slate `#96A7BB`. Dokumen ini
menjawab pertanyaan itu, mengusulkan pemetaan token, dan mencatat keputusan yang
dibutuhkan. Kode GUI tidak diubah sampai pemilik menyetujui.

## 1. Jawaban singkat

**Cocok, dengan syarat.** Keempat warna itu bisa menjadi identitas GUI jika:

1. krem dan cokelat tua menjadi netral hangat untuk permukaan dan teks;
2. slate tetap menjadi satu-satunya warna aksi, tetapi digelapkan menjadi
   `#4B5F77` di tema terang dan dipakai apa adanya (`#96A7BB`) di tema gelap;
3. oranye hanya menjadi warna merek di area maskot, bukan warna tombol, pilihan
   atau status.

Empat warna mentah itu **tidak cocok** dipakai langsung sebagai warna aksi:

- teks putih di atas oranye hanya **1,77:1** (minimal 4,5:1);
- oranye di atas krem hanya **1,64:1**, slate di atas krem **2,28:1**, dan teks
  putih di atas slate **2,46:1**. Ketiganya di bawah 3:1 untuk kontrol dan ikon;
- di tema gelap, oranye sangat dekat dengan kuning-amber peringatan `#FFBD5C`
  (jarak warna OKLab 0,037, di bawah ambang kerja 0,05 yang dipakai rencana ini).
  Tombol oranye berisiko terbaca sebagai "peringatan", padahal DESIGN.md melarang
  warna status di tombol.

Semua angka kontras di rencana ini berlaku untuk **pasangan yang diuji** di
bagian 6 saja. Pasangan lain harus diuji dulu sebelum dipakai; aturan
penempatan di bagian 6 menutup pasangan yang diketahui gagal.

## 2. Sumber dan batasan

- **Gambar referensi pemilik** (tempelan Orca). Rencana ini hanya memakai
  paletnya.
- **Maskot TaskBot** *(historis, digantikan oleh maskot v3 di K5)*
  `%USERPROFILE%\.taskbot\design\taskbot-mascot-512.png` dan
  SVG-nya (handoff `task_820bd58a642b`). Monyet bertopeng slate dan topi penyihir.
  Palet di sana diambil dari piksel referensi. Maskot sudah lolos review A dan
  masih **menunggu persetujuan pemilik**.
- **[DESIGN.md](../../DESIGN.md)** dan
  [sidecar lengkap](../../.impeccable/design-full.md): "The Quiet Control Room",
  satu aksen slate-teal `#3B6474`, *One Accent Rule*, *Words-With-Colour Rule*,
  tanpa gradien, tanpa bayangan pada kartu diam.
- **[PRODUCT.md](../../PRODUCT.md)**: satu pengguna (pemilik), mode kerja
  *Operate*, tema sistem/terang/gelap, *Brand Commitments: None recorded*.
  Palet ini akan menjadi komitmen merek pertama.
- **DEC-065**: font ikon dan dependensi terjemahan masih menunggu. Rencana ini
  tidak membutuhkan keduanya dan tidak menambah dependensi.

## 3. Audit warna sekarang (Impeccable colorize)

Mode permukaan adalah **Operate**: warna terutama menandai aksi, pilihan, status
dan arah. Warna langka supaya aksen punya bobot.

| Peran | Sumber sekarang | Nilai terang / gelap |
| --- | --- | --- |
| Aksen (tombol utama, penanda navigasi, meter, fokus, tautan) | `theme::accent` | `#3B6474` / `#7FAFC0` |
| Panel konten | `theme::configure`, `panel_fill` | `#F3F4F6` / `#131B24` |
| Sidebar | `theme::sidebar` | `#FAFAFB` / `#17212B` |
| Kartu, dialog | `window_fill` | `#FFFFFF` / `#1F2B37` |
| Garis kartu | `theme::border` | `#E3E5E8` / `#2E3B48` |
| Tepi field | `widgets.inactive.bg_stroke` | `#9EA8B1` / `#5C6E7E` |
| Teks / teks redup | `ink`, `weak_text_color` | `#1C2329`, `#3E4F5D` / `#E8EDF1`, `#C0CED9` |
| Pilihan | `selection.bg_fill` | `#E3ECEF` / `#24394A` |
| Status | `ui/components/status.rs` | hijau, amber, merah (terang dan gelap) |
| Banner peringatan | `theme::warning_banner` | `#FFF4CE` / `#433519` |
| Logo 16×16 | `ui/brand.rs` | teal tua, mint, putih |

Temuan audit:

- **Warna tersebar.** Selain `theme.rs`, warna ditulis langsung di
  `ui/components/status.rs`, `ui/components/action.rs`,
  `ui/components/table.rs`, `features/search/view.rs`,
  `features/db2_preview/view.rs` (banner kuning dan teks tinta disalin ulang)
  dan `features/dedupe/view.rs` (oranye untuk seri `OPERATOR_2`). DESIGN.md
  melarang warna di modul halaman.
- **Tombol utama selalu memakai aksen terang.** `action::primary` dan tombol
  **Search customers** memakai `theme::accent(false)` dengan teks putih di kedua
  tema. Kontrasnya cukup, tetapi tombol tidak mengikuti tema gelap.
- **Grafik dedupe sudah memakai oranye** (`#BE6F1F` / `#EEB057`) untuk seri
  kedua. Dengan palet baru, oranye itu bertemu oranye merek.
- **Status tidak bergantung pada warna saja:** setiap titik status selalu diikuti kata.
- Launcher Impeccable memperingatkan bahwa nilai `desktop` di bagian
  `## Platform` PRODUCT.md tidak dikenal dan memperlakukan proyek sebagai `web`.
  Ini hanya dilaporkan, tidak diubah dalam tugas ini.

## 4. Pilihan arah

| Opsi | Isi | Penilaian |
| --- | --- | --- |
| **A. Netral hangat + aksen slate (disarankan)** | Krem dan cokelat tua menjadi permukaan dan teks. Slate yang digelapkan menggantikan slate-teal sebagai aksen. Oranye hanya di maskot, kepala sidebar, halaman Help/About dan keadaan kosong. | Pasangan yang diuji di bagian 6 lulus, dengan aturan penempatan untuk pasangan yang gagal. *One Accent Rule* tetap. GUI terasa satu keluarga dengan maskot. |
| B. Aksen oranye | Oranye menjadi warna tombol dan pilihan. | Tidak disarankan. Teks putih gagal kontras, teks gelap di oranye (7,39:1) bisa, tetapi oranye bertabrakan dengan amber peringatan, terutama di tema gelap. |
| C. Hanya maskot | Tema tetap dingin seperti sekarang. Maskot dan ikon baru saja yang berubah. | Paling sedikit risiko, tetapi maskot hangat akan terlihat asing di atas abu-abu dingin. |

Strategi opsi A: suhu **hangat dan tenang**. Hubungan utama adalah krem lawan
cokelat tua (kontras teks 12–13:1). Slate tetap jarang dan berarti "bertindak di
sini". Oranye muncul dalam dosis kecil dan hanya sebagai tanda merek.

## 5. Pemetaan token opsi A

Nilai turunan dibuat dari hue keempat warna maskot: netral dari hue cokelat
(sekitar 20°), aksen dari hue slate (sekitar 213°).

### Tema terang

| Token | Sekarang | Usulan | Asal |
| --- | --- | --- | --- |
| `pane` | `#F3F4F6` | `#F3EDE2` | krem, digelapkan |
| `sidebar` | `#FAFAFB` | `#FBF6EC` | krem asli |
| `card` | `#FFFFFF` | `#FFFDF8` | krem, dicerahkan |
| `card-border` | `#E3E5E8` | `#E3D9CB` | hairline hangat |
| `field-edge` | `#9EA8B1` | `#8C7B6F` | cokelat pudar |
| `text` | `#1C2329` | `#3B2E29` | cokelat tua asli |
| `text-dim` | `#5B6670` (DESIGN.md), `#3E4F5D` (`theme.rs`) | `#6B5A51` | cokelat tua, dicerahkan |
| `text-faint` | `#8A949C` | `#77675D` | cokelat tua, dicerahkan |
| `primary` | `#3B6474` | `#4B5F77` | slate, digelapkan |
| `primary-hover` | `#335766` | `#41536A` | slate |
| `primary-pressed` | `#2B4A57` | `#374759` | slate |
| `primary-tint` | `#E3ECEF` | `#E4EAF1` | slate, sangat terang |
| `brand` (baru) | — | `#F4B776` | oranye asli, hanya isi bidang merek |
| `brand-ink` (baru) | — | `#8E5934` | oranye tua dari maskot, teks merek |
| `good`, `warning`, `failed` | tetap | tetap | — |
| `banner-warning` | `#FFF4CE` | tetap | — |

### Tema gelap

| Token | Sekarang | Usulan | Asal |
| --- | --- | --- | --- |
| `pane-dark` | `#131B24` | `#1F1916` | cokelat tua, digelapkan |
| `sidebar-dark` | `#17212B` | `#261E1B` | cokelat tua |
| `card-dark` | `#1F2B37` | `#2E2521` | cokelat tua |
| `card-border-dark` | `#2E3B48` | `#453833` | cokelat tua |
| `field-edge-dark` | `#5C6E7E` | `#85756A` | cokelat pudar |
| `text-dark` | `#E8EDF1` | `#FBF6EC` | krem asli |
| `text-dim-dark` | `#A9B4BD` (DESIGN.md), `#C0CED9` (`theme.rs`) | `#CDBFB3` | krem, digelapkan |
| `text-faint-dark` (baru) | — | `#A8988C` | krem, digelapkan |
| `primary-dark-mode` (teks, garis, meter, fokus) | `#7FAFC0` | `#A9B8CA` | slate, dicerahkan |
| `primary-fill-dark` (baru, isi tombol) | — | `#96A7BB` | slate asli, teks `#1F1916` |
| `primary-tint-dark-mode` | `#24394A` | `#3A4757` | slate gelap |
| `brand` | — | `#F4B776` | oranye asli |
| `good-dark`, `warning-dark`, `failed-dark` | tetap | tetap (lihat keputusan K3) | — |
| `banner-warning-dark` | `#433519` | tetap | — |

Tema gelap dirancang sendiri, bukan hasil membalik tema terang. Permukaan naik
setingkat dari panel ke sidebar ke kartu, dan tombol utama memakai slate asli
dengan teks gelap.

### 5.1 Token yang ditambahkan audit 22 Desember

Peran berikut terlihat di layar, tetapi tidak ada di dua tabel di atas (F816). Nilainya usulan dan
ikut disetujui atau ditolak bersama K1.

| Token | Dipakai untuk | Terang | Gelap |
| --- | --- | --- | --- |
| `control` | Isi tombol sekunder dan pilihan saat diam | `#F1E9DC` | `#3A2F2A` |
| `control-hover` | Isi yang sama saat hover. Sekarang abu-abu bawaan egui | `#E8DECF` | `#463A34` |
| `row-stripe` | Baris belang di tabel | `#F8F2E8` | `#332A25` |
| `popup-edge` | Tepi menu dan jendela. Sekarang abu-abu bawaan egui | sama dengan `card-border` | sama dengan `card-border-dark` |
| `field-fill` | Isi field | sama dengan `card` | sama dengan `card-dark` |
| `error-text`, `warning-text` | Teks galat dan peringatan | sama dengan `failed`, `warning` | sama dengan `failed-dark`, `warning-dark` |

Rasio yang dihitung (minimal 4,5 untuk teks, 3 untuk tepi):

| Pasangan | Terang | Gelap |
| --- | --- | --- |
| Teks / teks redup di `control` | 10,83 / 5,44 | 12,03 / 7,22 |
| Teks / teks redup di `control-hover` | 9,81 / 4,92 | 10,18 / 6,11 |
| Teks / teks redup di `row-stripe` | 11,72 / 5,88 | 13,01 / 7,81 |
| Tepi field di `control` / `control-hover` | 3,37 / 3,05 | **2,93 / 2,48, gagal** |
| Peringatan di `control` / `control-hover` | **4,46 / 4,04, gagal** | 7,83 / 6,62 |
| Gagal di `control` / `control-hover` | 4,79 / **4,34, gagal** | 5,62 / 4,75 |

Aturan tambahan:

- Jangan menaruh teks status di atas tombol atau `control`. Status tetap titik dan kata di kartu,
  panel atau baris belang.
- Di baris terpilih, teks peringatan terang (4,44) dan teks gagal gelap (4,10) tidak lulus. Pakai
  titik berwarna dan kata dengan warna teks biasa.
- Di tema gelap, tepi field tidak menjadi satu-satunya tanda di atas `control` atau baris terpilih
  (2,14). Isi yang berbeda dan label harus ikut menandainya.
- `text-faint` dan `text-faint-dark` tidak dipakai kode mana pun. Hapus dari T2, kecuali ada peran
  yang jelas.

## 6. Bukti kontras

Rasio dihitung dengan rumus luminans relatif WCAG 2.x. Syarat: teks biasa 4,5:1;
teks besar, kontrol, ikon dan cincin fokus 3:1. Tabel ini hanya membuktikan
pasangan yang tercantum. Uji T2 harus memeriksa setiap pasangan teks dan latar
yang benar-benar dipakai, bukan hanya tabel ini.

| Pasangan | Rasio | Syarat | Hasil |
| --- | --- | --- | --- |
| Teks `#3B2E29` di kartu `#FFFDF8` | 12,84 | 4,5 | lulus |
| Teks di panel `#F3EDE2` | 11,20 | 4,5 | lulus |
| Teks redup `#6B5A51` di panel | 5,62 | 4,5 | lulus |
| Teks samar `#77675D` di panel / kartu / sidebar | 4,64 / 5,32 / 5,02 | 4,5 | lulus |
| Teks redup `#6B5A51` di baris terpilih `#E4EAF1` | 5,41 | 4,5 | lulus |
| Aksen `#4B5F77` di sidebar / baris terpilih | 6,09 / 5,41 | 4,5 | lulus |
| Tepi field `#8C7B6F` di kartu / panel / sidebar | 3,99 / 3,48 / 3,77 | 3 | lulus |
| Aksen `#4B5F77` di kartu (fokus, tautan, meter) | 6,45 | 3 dan 4,5 | lulus |
| Putih di tombol `#4B5F77` / hover / ditekan | 6,56 / 7,86 / 9,51 | 4,5 | lulus |
| Teks di baris terpilih `#E4EAF1` | 10,78 | 4,5 | lulus |
| Teks merek `#8E5934` di kartu / sidebar | 5,69 / 5,37 | 4,5 | lulus |
| Cokelat tua di bidang oranye `#F4B776` | 7,39 | 4,5 | lulus |
| Status hijau / amber / merah di kartu terang | 5,65 / 5,29 / 5,68 | 4,5 | lulus |
| Gelap: teks `#FBF6EC` di kartu `#2E2521` | 13,90 | 4,5 | lulus |
| Gelap: teks redup / samar di kartu | 8,34 / 5,37 | 4,5 | lulus |
| Gelap: teks redup / samar di panel | 9,68 / 6,23 | 4,5 | lulus |
| Gelap: teks redup / samar di sidebar `#261E1B` | 9,11 / 5,87 | 4,5 | lulus |
| Gelap: teks redup di baris terpilih `#3A4757` | 5,27 | 4,5 | lulus |
| Gelap: tepi field `#85756A` di kartu / panel / sidebar | 3,39 / 3,93 / 3,70 | 3 | lulus |
| Gelap: aksen `#A9B8CA` di kartu / panel / sidebar | 7,41 / 8,60 / 8,10 | 4,5 | lulus |
| Gelap: teks `#1F1916` di tombol `#96A7BB` / hover / ditekan | 7,07 / 8,60 / 10,23 | 4,5 | lulus |
| Gelap: tombol `#96A7BB` terhadap kartu | 6,09 | 3 | lulus |
| Gelap: aksen di baris terpilih `#3A4757` (penanda dan teks) | 4,69 | 4,5 | lulus |
| Gelap: oranye di kartu | 8,47 | 3 | lulus |
| Gelap: status hijau / amber / merah di kartu | 7,58 / 9,04 / 6,48 | 4,5 | lulus |

Pasangan yang **gagal** dan karena itu tidak dipakai:

| Pasangan | Rasio |
| --- | --- |
| Putih di oranye `#F4B776` | 1,77 |
| Oranye di krem | 1,64 |
| Slate `#96A7BB` di krem | 2,28 |
| Putih di slate `#96A7BB` | 2,46 |
| Tombol `#4B5F77` di kartu gelap (jika tombol tetap memakai aksen terang) | 2,28 |
| Tepi field `#7A6A60` di kartu gelap (draf pertama) | 2,89 |
| Teks samar `#7D6C62` di panel terang (draf pertama) | 4,30 |
| Tepi field `#9A8A7E` di panel terang (draf kedua) | 2,86 |
| Teks samar `#77675D` di baris terpilih terang `#E4EAF1` | 4,47 |
| Teks samar gelap `#A8988C` di baris terpilih gelap `#3A4757` | 3,40 |

Aturan yang menutup pasangan gagal:

- **Tepi field** memakai `#8C7B6F` (terang) dan `#85756A` (gelap), yang lulus
  di kartu, panel dan sidebar.
- **Baris terpilih** tidak memakai teks samar. Teks sekunder di baris terpilih
  naik ke teks redup (`#6B5A51` terang, `#CDBFB3` gelap), dan hint atau
  placeholder di baris itu memakai teks redup juga.
- **Warna di latar baru** (misalnya banner, tooltip, atau isi oranye) hanya
  dipakai setelah pasangan itu masuk ke uji T2.

Garis kartu `#E3D9CB` (1,37:1) dan pilihan `#E4EAF1` (1,19:1) hanya pemisah
dekoratif, sama seperti sekarang. Baris terpilih tetap punya penanda aksen 3 px
dan teks tebal, jadi tidak bergantung pada isi warnanya.

## 7. Buta warna

Jarak OKLab setelah simulasi Machado 2009 (keparahan penuh). Ambang 0,05 adalah
heuristik desain untuk rencana ini, bukan ukuran persepsi manusia. Simulasi
juga tidak mewakili semua bentuk atau tingkat buta warna. Pasangan di bawah
ambang diperlakukan sebagai berisiko tertukar.

| Pasangan | Normal | Deutan | Protan | Tritan |
| --- | --- | --- | --- | --- |
| Aksen `#4B5F77` lawan merah gagal | 0,204 | 0,137 | 0,087 | 0,261 |
| Aksen lawan hijau baik | 0,130 | 0,088 | 0,106 | 0,055 |
| Aksen lawan amber peringatan | 0,173 | 0,172 | 0,143 | 0,177 |
| Gelap: aksen `#A9B8CA` lawan hijau | 0,128 | 0,063 | 0,084 | 0,090 |
| Gelap: aksen lawan merah | 0,166 | 0,089 | 0,106 | 0,199 |
| Gelap: aksen lawan amber | 0,179 | 0,182 | 0,160 | 0,137 |
| Gelap: isi tombol `#96A7BB` lawan hijau | 0,137 | 0,084 | 0,113 | 0,098 |
| Gelap: isi tombol lawan merah | 0,172 | 0,105 | **0,067** | 0,200 |
| Gelap: isi tombol lawan amber | 0,208 | 0,215 | 0,178 | 0,168 |
| Gelap: oranye lawan aksen | 0,146 | 0,146 | 0,123 | 0,138 |
| Hijau lawan merah (terang, sudah ada) | 0,261 | **0,056** | 0,084 | 0,298 |
| Hijau lawan merah (gelap, sudah ada) | 0,254 | **0,026** | 0,116 | 0,285 |
| Oranye lawan amber (terang) | 0,289 | 0,288 | 0,295 | 0,281 |
| Oranye tua `#8E5934` lawan amber (terang) | **0,042** | **0,042** | **0,038** | **0,028** |
| Oranye lawan amber (gelap) | **0,037** | **0,037** | **0,039** | **0,007** |

Kesimpulan:

- Aksen slate, terang dan gelap, berada di atas ambang terhadap ketiga warna
  status dalam simulasi ini. Jarak terendah adalah aksen gelap lawan hijau
  untuk deutan (0,063) dan isi tombol gelap lawan merah untuk protan (0,067),
  jadi keduanya tidak boleh menjadi satu-satunya pembeda.
- Hijau lawan merah sudah di bawah atau dekat ambang untuk deutan sekarang.
  Aturan "titik selalu diikuti kata" tetap wajib; warna status tidak pernah
  dianggap cukup sendirian.
- Oranye merek dan amber peringatan berada di bawah ambang di tema gelap, dan
  oranye tua di bawah ambang terhadap amber di tema terang. Karena itu oranye
  **tidak boleh** muncul di area yang menampilkan status atau di grafik.

## 8. Keadaan (states)

| Keadaan | Terang | Gelap |
| --- | --- | --- |
| Tombol utama diam | isi `#4B5F77`, teks putih | isi `#96A7BB`, teks `#1F1916` |
| Hover | `#41536A` | `#A9B8CA` |
| Ditekan | `#374759` | `#BCC8D6` |
| Fokus keyboard | cincin 2 px `#4B5F77` | cincin 2 px `#A9B8CA` |
| Nonaktif | `disabled_alpha` 0,65 seperti sekarang, alasan ditulis di samping | sama |
| Tombol sekunder | kartu, tepi field, teks cokelat tua | kartu gelap, tepi field gelap, teks krem |
| Destruktif | tombol sekunder dengan teks merah, di balik konfirmasi | sama |
| Navigasi dan baris terpilih | isi `#E4EAF1`, penanda 3 px aksen, teks sekunder memakai teks redup | isi `#3A4757`, penanda 3 px aksen, teks sekunder memakai teks redup |
| Field diam / hover | tepi `#8C7B6F` / tepi aksen 1,5 px | tepi `#85756A` / tepi aksen 1,5 px |
| Meter | jalur `card-border`, isi aksen | sama |
| Status | titik + kata, warna tetap | titik + kata, warna tetap |
| Banner peringatan | `#FFF4CE`, teks cokelat tua | `#433519`, teks krem |
| Kosong / tanpa data | maskot kecil boleh tampil di keadaan kosong, teks tetap menjelaskan | sama |
| Latar *doodle* | tetap memakai aksen yang ditipiskan | sama |
| Grafik dedupe | seri 1 aksen + titik bulat; seri 2 cokelat tua `#3B2E29` (terang) atau krem `#FBF6EC` (gelap) + kotak | sama |

Seri kedua grafik dedupe sekarang oranye. Karena oranye menjadi warna merek dan
berdekatan dengan amber, seri itu pindah ke tinta dengan bentuk penanda yang
berbeda, dan nama operator tetap tertulis.

## 9. Tempat oranye boleh muncul

- maskot di kepala sidebar (rail 56 pt memakai versi ikon);
- ikon jendela dan judul (menggantikan piksel 16×16 di `ui/brand.rs`; sudah
  dipasang, lihat T3);
- halaman Help/About dan layar Setup pertama;
- ilustrasi keadaan kosong.

Oranye tidak muncul di tombol, navigasi, field, meter, status, banner, grafik
atau teks isi.

## 10. Tahap implementasi setelah disetujui

Setiap tahap adalah cabang sendiri dari `forge` dan melewati review A.

**T0 dan T1 selesai pada 24 Desember 2026** ([catatan](../activities/2026-12-24-gui-layout.md)), dengan warna sekarang.
Tombol utama di tema gelap masih memakai isi yang sama dan hanya mendapat tepi yang terlihat, karena K2 belum dijawab.

**Urutan setelah audit 22 Desember.** T0 dan T1 tidak menunggu keputusan. T2 menunggu K1, K2 dan K3.
T4 menunggu K1 dan K4.

0. **T0 Perbaiki cacat sekarang, dengan palet sekarang.**
   - Ganti 11 pemakaian warna galat dan peringatan bawaan egui dengan warna status yang sudah lulus
     (F813).
   - Buat `action::primary` menerima tema dan keadaan (F814). Sekarang isinya tetap, dan di tema
     terang tepi hover, tekan dan fokus berwarna sama dengan isinya. Pakai juga untuk tombol Search.
     Tanpa ini, tabel keadaan di bagian 8 tidak bisa dipenuhi.
   - Naikkan kontras tepi field ke minimal 3:1 di kartu dan panel (F815).
   - Uji: rasio setiap pasangan dihitung dari token, isi tombol berbeda saat diam, hover dan
     ditekan, dan cincin fokus minimal 3:1 terhadap isi atau kartu di kedua tema.
1. **T1 Pusatkan warna, tanpa perubahan tampilan.** Pindahkan semua warna dari
   `status.rs`, `action.rs`, `table.rs`, `search/view.rs`, `db2_preview/view.rs`
   dan `dedupe/view.rs` ke fungsi di `ui/theme.rs`. Tambahkan uji yang gagal jika
   `Color32::from_rgb` muncul di luar `ui/theme.rs` dan `ui/brand.rs`.
2. **T2 Ganti token.** Terapkan tabel bagian 5, termasuk tombol utama yang
   mengikuti tema. Tambahkan uji unit yang menghitung rasio kontras setiap
   pasangan di bagian 6 dari token di `theme.rs`, sehingga perubahan warna
   berikutnya tidak bisa diam-diam turun di bawah ambang.
3. **T3 Maskot.** Rencana awal *(historis)*: PNG dari SVG (16, 24, 32, 48, 64,
   256 px), tanpa dependensi baru (DEC-065), untuk ikon jendela, kepala sidebar
   dan keadaan kosong. **Yang dipasang:** gambar v3 tanpa bintang apa adanya,
   dengan latar krem dibuat transparan, sebagai ikon jendela (256 px, diperkecil
   oleh eframe) dan tanda 32 pt di header di samping judul "TaskBot" (PNG 32, 48
   atau 64 px sesuai skala layar). Sidebar tidak punya logo sendiri, jadi tanda
   header itulah satu-satunya merek di dalam aplikasi. Keadaan kosong dan
   Help/About belum memakai maskot. Warna tema tidak berubah.
4. **T4 Catatan desain.** Perbarui DESIGN.md dan sidecar (nama *North Star* tetap
   atau diganti, lihat K4), isi *Brand Commitments* di PRODUCT.md, catat DEC baru
   dan catatan aktivitas.

## 11. Verifikasi yang direncanakan

- `cargo fmt --check`, `cargo clippy` dan `cargo test` di `gui/` dengan
  `CARGO_TARGET_DIR` pribadi di worktree, termasuk uji *drift* yang sudah ada.
- Uji kontras baru (T2) dan uji larangan warna di modul halaman (T1).
- Tangkapan layar fixture sintetis (`populated`, `empty`, `db_down`, `large`,
  kasus dedupe) dalam tema terang dan gelap, pada skala Windows 100% dan 150%,
  dibandingkan sebelum dan sesudah.
- Pemeriksaan visual simulasi deutan dan protan atas tangkapan layar Dashboard,
  Runs dan Dedupe.
- Fokus keyboard terlihat di setiap halaman; Narrator membaca nama yang sama
  seperti sebelumnya (warna tidak mengubah nama aksesibilitas).
- Data hanya sintetis. Tidak ada tangkapan layar dengan data pelanggan nyata.

Angka di bagian 6 dan 7 dihitung untuk rencana ini dengan skrip Python lokal
(rumus WCAG dan matriks Machado 2009). Uji T2 akan menjadikannya bukti yang bisa
diulang di repositori.

## 12. Keputusan pemilik

### K1 · Arah warna

- **Putuskan:** apakah GUI memakai palet maskot?
- **Pilihan:** A netral hangat + aksen slate; B aksen oranye; C hanya maskot.
- **Saran:** A.
- **Mengapa penting:** mengganti seluruh tampilan dan menjadi komitmen merek
  pertama di PRODUCT.md.
- **Menghambat:** T2 sampai T4. Koreksi 22 Desember: T1 tidak mengubah tampilan, jadi tidak
  menunggu keputusan ini. Usulan token di bagian 5.1 ikut diputuskan di sini.
- **Dicatat di:** DEC baru, PRODUCT.md, DESIGN.md.
- **Keputusan Anda:**

### K2 · Tombol utama di tema gelap

- **Putuskan:** tombol utama mengikuti tema (slate asli dengan teks gelap) atau
  tetap memakai warna tema terang di kedua tema seperti sekarang?
- **Pilihan:** ikuti tema; tetap seperti sekarang.
- **Saran:** ikuti tema. Dengan palet baru, tombol terang di kartu gelap hanya
  2,28:1 terhadap kartunya.
- **Menghambat:** T2.
- **Keputusan Anda:**

### K3 · Amber peringatan di tema gelap

- **Putuskan:** biarkan `warning-dark` `#FFBD5C` dan jaga oranye jauh dari area
  status, atau geser peringatan ke kuning `#E8CF5A`?
- **Pilihan:** biarkan; geser ke kuning.
- **Saran:** biarkan dan jaga aturan bagian 9. Kuning `#E8CF5A` (9,63:1 di kartu
  gelap) memang lebih jauh dari oranye (jarak 0,077), tetapi dalam simulasi
  deutan jaraknya 0,046, masih di bawah ambang kerja. Menggeser warna status
  tidak menghilangkan risiko itu, sedangkan aturan penempatan menghindarinya.
- **Menghambat:** T2.
- **Keputusan Anda:**

### K4 · Nama arah desain

- **Putuskan:** tetap "The Quiet Control Room" atau nama baru yang memuat maskot?
- **Saran:** tetap. Arah Operate yang tenang tidak berubah; hanya suhu warna.
- **Menghambat:** T4.
- **Keputusan Anda:**

### K5 · Persetujuan maskot

- **Putuskan:** setujui maskot di `%USERPROFILE%\.taskbot\design\` (handoff
  `task_820bd58a642b`, historis) atau minta perubahan.
- **Saran:** setujui sebelum T3. T1 dan T2 bisa berjalan tanpa maskot.
- **Menghambat:** T3.
- **Keputusan Anda:** maskot v3 tanpa bintang disetujui dan dipasang di GUI
  (17 Desember 2026: "lalu implementasikan maskot v3 tanpa bintang ke GUI").
  Sumber: `%USERPROFILE%\.taskbot\design\python-rust-v3\python-rust-v3-no-stars.png`.
  K1–K4 tetap terbuka.

Pertanyaan ini juga tercatat sebagai GUI Q7 di
[tanya jawab pemilik](2026-11-26-plan-owner-questions-and-answers.md#gui-plan-questions).
