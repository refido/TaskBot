# Verifikasi GUI, sesi backend dan ringkasan live

12 Desember 2026 · [Plan](../plans/2026-12-12-plan-gui-live-monitor.md) ·
[Panduan](../guides/gui-user-guide.md)

Diuji pada perubahan lokal `feature/gui-live-monitor-1212` di atas
`30447c91340f4826c28bd5ee871db3d334739767`. Perubahan belum di-commit.
Pengujian memakai salinan terisolasi tanpa dotenv asli, data sintetis,
port loopback sementara dan direktori build tersendiri.

## Perubahan yang diperiksa

- **R10**. Pemeriksaan ulang [15 jalur](2026-12-12-audit-status-plan.md#cleanup-lokal-r10)
  menemukan nol direktori tersisa. Tidak membuka laporan operasional.
- **Dashboard**. [Watch](../../gui/src/ui/shell.rs) membuka detail ID yang
  dipilih. [Controller](../../gui/src/controller.rs) mempercepat polling
  Dashboard ketika run terbaru aktif. [Runs](../../gui/src/features/runs/view.rs)
  mengutamakan snapshot berjalan dan membedakan data terlambat.
- **Live**. [Tes GUI](../../gui/src/read_tests.rs) memeriksa perubahan
  jumlah, pembacaan akhir dan masking. [Tes API](../../tests/contract/test_api_run_summary.py)
  mencakup pembaca saat writer mengubah berkas, penolakan identitas salah,
  ETag dan respons kondisional. Angka dari laporan pemilik tidak digunakan.
- **Backend**. [Uji sesi](../../gui/src/backend/session.rs) memeriksa
  kebutuhan autentikasi, penolakan sesi selesai, pemeriksaan sebelum Stop,
  konfirmasi dan batas Force. [Uji launcher](../../tests/unit/test_backend_launcher.py)
  menjalankan proses sintetis Windows dan memverifikasi force saja tidak
  mengakhiri launcher sebelum stop. [Kontrak](../../tests/contract/test_api_diagnostics.py)
  memeriksa header opt-in dan penolakan tanpa autentikasi.
- **Tampilan**. Pratinjau dari mesh egui dengan fixture di salinan sementara
  mencakup Dashboard terang 1100×760, gelap 720×520 dan Runs 1050×760.
  Ikon sempat bertumpuk dengan label di sidebar lebar. Setelah dipisah,
  pratinjau lebar memperlihatkan ikon dan label terpisah. Pemeriksaan
  dilakukan sebelum penyesuaian akhir meter dan label. Tidak ada kode
  pratinjau pada executable rilis.

## Perintah dan hasil

Dari root salinan uji terisolasi, gunakan `CARGO_TARGET_DIR` unik dan
`LOCALAPPDATA` sementara. Arahkan `PLAYWRIGHT_BROWSERS_PATH` ke instalasi
browser uji yang tersedia sebelum mengganti lokasi data lokal.

```powershell
uv sync --locked --offline
$cases = @(
    'tests/unit/test_backend_launcher.py', 'tests/contract/test_api_diagnostics.py',
    'tests/contract/test_api_openapi.py', 'tests/unit/test_logging_levels.py',
    'tests/contract/test_api_run_summary.py', 'tests/contract/test_api_standalone_runs.py',
    'tests/unit/test_standalone_runs.py', 'tests/contract/test_api_http.py'
)
uv run --locked --offline python -m pytest @cases -q -rs --basetemp ./allfocused
$changed = @('api_server.py', 'taskbot_serve.py', 'src/api/http/routes.py',
    'tests/unit/test_backend_launcher.py', 'tests/contract/test_api_diagnostics.py')
uv run --locked --offline ruff check @changed
uv run --locked --offline ruff format --check @changed
uv run --locked --offline mypy @changed
Set-Location gui
cargo fmt --check
cargo test --locked --offline --features fixture -- --test-threads=3
cargo clippy --offline --locked --features fixture --all-targets
cargo build --release --offline --locked --bin taskbot-gui
```

| Pemeriksaan | Hasil lokal |
| --- | --- |
| GUI | 275 lulus, 5 ignored, 0 gagal. Uji awal menemukan label status duplikat dan fixture socket Windows yang kadang mengembalikan Unknown. Label disatukan dan socket fixture memakai mode blocking dengan timeout lama. |
| Python | 215 lulus, 19 dilewati karena symlink tidak tersedia atau perlu opt-in PostgreSQL. Tiga error awal Swagger selesai setelah mengarahkan Playwright ke Chromium yang telah terpasang. |
| Ruff dan mypy | Lulus pada lima berkas Python yang berubah. |
| Rust | Format dan build release lulus. Clippy melaporkan satu peringatan ukuran varian enum pada `gui/src/read.rs` yang tidak diubah. |
| Paket lokal | ZIP unsigned di `dist/gui-monitor-30447c9/taskbot-gui-portable.zip`. SHA-256 executable setelah ekstraksi sama dengan build asli, `D409674E3239108F02937A5931B3B87EBF2352C1E9A559DBA87C97AE8FFF194B`. |

## Batas verifikasi

Belum ada uji dua jendela desktop bersama backend operasional, pemeriksaan
Narrator dan semua skala Windows, atau verifikasi data pelanggan. Suite
Python penuh, PostgreSQL dan golden master belum dijalankan. Bukti ini
tidak menutup F743–F747, persetujuan pilot atau distribusi bertanda tangan.
Sesi pra-pembaruan yang tidak menyediakan identitas lokal perlu dihentikan
dari launcher asal. Permintaan Force harus diikuti pemeriksaan recovery.
