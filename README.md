# 24hoursosmstatsindonesia

Statistik OpenStreetMap Indonesia dalam 24 jam terakhir. Diperbarui otomatis setiap jam oleh GitHub Actions dan ditampilkan lewat GitHub Pages (gratis).

## Isi website

| # | Fitur | Sumber data |
|---|-------|-------------|
| 1 | Top 10 kontributor | OSM API `/changesets` |
| 2 | Tag yang paling banyak disentuh | Replikasi diff per jam planet.openstreetmap.org |
| 3 | Issue/warning terbanyak | Osmose (`/en/issues/open.json`) |
| 4 | Jumlah created, modified, deleted | Replikasi diff per jam |
| 5 | Top 10 provinsi | OSM API `/changesets` + batas provinsi geoBoundaries |
| 6 | Jumlah new mapper | OSM API `/users` (tanggal akun dibuat) |
| 7 | Diskusi changeset | OSM API `/changesets` (`comments_count`) |
| 8 | Topik forum OSM | Forum community.openstreetmap.org (Discourse) |
| 9 | Catatan peta dibuka/diselesaikan | OSM API `/notes` |
| 10 | Sambut new mapper (tombol kirim pesan) | OSM API `/users` |
| 11 | Changeset yang perlu dicek | Diff per jam + umur akun |
| 12 | Editor, hashtag, jam paling sibuk, peta sebaran | OSM API `/changesets` |
| 13 | Tren 7 hari | Riwayat yang disimpan di cache |
| 14 | Proyek HOT Tasking Manager | API Tasking Manager |
| 15 | Edit terorganisir | Daftar akun di `config/organised_editing.json` |
| 16 | Ringkasan harian Telegram | Bot Telegram (opsional) |

## Cara pasang

1. Buat repo baru di GitHub bernama `24hoursosmstatsindonesia` (public).
2. Upload semua isi folder ini ke repo tersebut (termasuk folder `.github`).
3. Buka **Settings → Pages**, pada **Source** pilih **GitHub Actions**.
4. Buka tab **Actions**, pilih workflow **Update statistik 24 jam**, klik **Run workflow**.
5. Jalan pertama butuh sekitar 15–30 menit karena harus memproses 25 file diff. Setelah itu tiap jam cukup beberapa menit.
6. Website ada di `https://<username>.github.io/24hoursosmstatsindonesia/`.

`site/data.json` yang ikut di repo hanya data contoh untuk melihat tampilan. Isinya akan diganti data asli begitu workflow jalan.

## Cara kerja

- `scripts/build_stats.py` mengambil semua data lalu menulis `site/data.json`. Hanya memakai pustaka standar Python.
- `site/index.html` membaca `data.json` dan menampilkannya.
- Folder `cache/` (disimpan dengan actions/cache) berisi ringkasan diff per jam, batas provinsi dan snapshot Osmose, supaya tiap jam hanya memproses 1 file diff baru.

## Ringkasan harian ke Telegram (opsional)

1. Di Telegram, chat dengan **@BotFather**, kirim `/newbot`, ikuti langkahnya, lalu salin token yang diberikan.
2. Masukkan bot itu ke channel atau grup komunitas sebagai admin.
3. Di repo GitHub, buka **Settings → Secrets and variables → Actions → New repository secret**, lalu buat dua secret:
   - `TELEGRAM_BOT_TOKEN` berisi token dari BotFather
   - `TELEGRAM_CHAT_ID` berisi `@namachannel` (channel publik) atau ID angka grup, misalnya `-1001234567890`
4. Ringkasan dikirim sekali sehari sekitar pukul 07.23 WIB. Untuk mencoba langsung, buka tab Actions, pilih **Run workflow**, centang **Kirim ringkasan ke Telegram sekarang**.

Pesan dikirim atas nama bot dan diberi label ringkasan otomatis. Token tidak pernah tertulis di kode.

## Edit terorganisir

Isi `config/organised_editing.json` dengan nama tim dan username OSM anggotanya, contohnya `{"Nama Tim": ["user1", "user2"]}`. Daftar resmi ada di halaman wiki OSM *Organised Editing/Activities*. Kotak ini baru muncul di website setelah file tersebut diisi.

## Batasan yang perlu diketahui

- **Provinsi** ditentukan dari titik tengah kotak (bbox) changeset. Changeset yang lebarnya lebih dari 5 derajat dilewati, karena itu biasanya edit massal lintas wilayah.
- **Batas provinsi** dari geoBoundaries mungkin masih versi 34 provinsi (sebelum pemekaran Papua). Kalau perlu 38 provinsi, ganti `cache/provinces.geojson` dengan file batas yang lebih baru.
- **Tag "disentuh"** dihitung dari semua tag pada elemen yang dibuat atau diubah. Diff OSM tidak menyimpan versi sebelumnya, jadi tag yang tidak berubah pada elemen yang dimodifikasi ikut terhitung.
- **Issue Osmose** bukan per 24 jam secara langsung. Website membandingkan jumlah issue terbuka sekarang dengan snapshot sekitar 24 jam lalu. Perbandingan ini baru muncul setelah situs berjalan satu hari. Osmose juga tidak memperbarui setiap provinsi setiap jam.
- **New mapper** = akun yang dibuat dalam 30 hari terakhir (ubah `NEW_MAPPER_DAYS` di script).
- **Diskusi** = changeset dalam jendela 24 jam yang punya komentar. Komentar baru pada changeset lama tidak terhitung.
- **Changeset yang perlu dicek** hanya ditandai dengan aturan sederhana (penghapusan di atas 500 objek, penghapusan lebih dari separuh isi changeset, atau akun baru dengan lebih dari 500 perubahan). Tanda ini bukan tuduhan, hanya petunjuk untuk dilihat.
- **Tren 7 hari** baru terisi setelah situs berjalan beberapa hari, karena riwayat mulai dicatat sejak fitur ini dipasang.
- **Tasking Manager**: alamat API-nya bisa berubah. Kalau tidak tersambung, kotaknya menampilkan pesan dan bagian lain tetap jalan.
- Jadwal GitHub Actions bisa terlambat beberapa menit saat server GitHub sibuk. Workflow terjadwal juga berhenti otomatis kalau repo tidak ada aktivitas selama 60 hari.

## Lisensi data

Data © kontributor OpenStreetMap (ODbL). Issue dari Osmose. Batas provinsi dari geoBoundaries (CC BY 4.0).
