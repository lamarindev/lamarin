# lamarin

[![python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![playwright](https://img.shields.io/badge/playwright-1.45%2B-2EAD33?logo=playwright&logoColor=white)](https://playwright.dev/python/)
[![sqlite](https://img.shields.io/badge/sqlite-builtin-003B57?logo=sqlite&logoColor=white)](https://sqlite.org/)
[![license](https://img.shields.io/badge/license-MIT-black)](LICENSE)

Cari lowongan, nilai kecocokannya, susun surat, lalu lamar dari terminal.
Portal yang didukung: Kalibrr, Glints, Dealls, Jobstreet, LinkedIn.

Python 3.11, Typer, Rich, Playwright, SQLite. Tanpa database server, tanpa akun
layanan pihak ketiga.

Yang dipotong: buka portal, baca syarat, salin CV, tulis surat, catat status.
Yang tidak dipotong: keputusan melamar dan pemeriksaan terakhir sebelum kirim.

## Pasang

```bash
git clone https://github.com/lamarindev/lamarin
cd lamarin
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
lamarin init
```

Butuh Google Chrome terpasang. Set `LAMARIN_CHROME` kalau lokasinya tidak standar.

## Pakai

```bash
lamarin login kalibrr                      # sekali per portal, sesi disimpan
lamarin go "backend" -j 5                  # cari, pilih, lalu agent yang isi form
lamarin search "backend" -p kalibrr,glints,dealls -n 20
lamarin list -s 60                         # yang skornya 60 ke atas
lamarin tailor af6a5838                    # lihat suratnya dulu
lamarin apply af6a5838 --mode assisted
lamarin track
lamarin export -o lamaran.csv
lamarin panel --buka                      # satu halaman HTML lokal
```

```
┏━━━━━━━━━━┳━━━━━━┳━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━━━━┓
┃ id       ┃ skor ┃ posisi           ┃ perusahaan   ┃ portal    ┃ posting    ┃
┡━━━━━━━━━━╇━━━━━━╇━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━━━━┩
│ af6a5838 │   72 │ Backend Engineer │ PT Contoh    │ kalibrr   │ 2026-11-25 │
│ 62022695 │   67 │ Backend (INA)    │ VLink        │ glints    │ 2026-12-01 │
└──────────┴──────┴──────────────────┴──────────────┴───────────┴────────────┘
```

Perintah lain: `lamarin status`, `lamarin portals`, `lamarin doctor`,
`lamarin config show`.

## Portal dan jalurnya

| portal | data lowongan | lamar |
|---|---|---|
| kalibrr | API JSON `kjs/job_board/search` | browser, form diisi |
| glints | `__NEXT_DATA__`, halaman lanjut lewat GraphQL dari dalam tab | browser |
| dealls | API `api.sejutacita.id/v1/explore-job/job` | browser |
| jobstreet | browser, kartu DOM (API-nya 403 Cloudflare) | browser, assisted |
| linkedin | endpoint guest, tanpa login | manual, buka halaman |
| ats | API publik Greenhouse, Lever, Ashby, Workday | browser, form diisi |

## ATS perusahaan

Portal lowongan itu berisiko dan penuh captcha. Situs karier perusahaan sendiri
(Greenhouse, Lever, Ashby, Workday) jauh lebih ramah: API-nya terbuka, formulirnya
milik perusahaan, dan sebagian besar tidak butuh akun.

```bash
lamarin ats add greenhouse:gitlab          # atau tempel URL kariernya
lamarin ats add https://jobs.ashbyhq.com/linear
lamarin ats add workday:salesforce.wd12.myworkdayjobs.com/salesforce/External_Career_Site
lamarin ats list
lamarin ats check greenhouse:gitlab        # uji dulu, tanpa menyimpan
lamarin search "backend" -p ats -n 10
```

iCIMS dikenali dari URL-nya tapi belum didukung. Workday boleh discan, tapi
melamarnya tetap assisted karena kandidat wajib punya akun di sana.

## Agent pengisi form

`apply` dan `go` tidak memakai daftar selector yang ditulis tangan. Agent memotret
form apa pun, membaca label tiap kolom, mencocokkannya dengan profil dan bank
jawaban, lalu mengisi: teks, dropdown, radio, checkbox, upload CV, dan surat
lamaran. Form bertahap pun diikuti, tombol Lanjut diklik sampai halaman terakhir.

Yang dikerjakan di form GitLab sungguhan: 11 kolom terisi (nama depan, nama
belakang, email, telepon, negara, LinkedIn, gender, tiga pertanyaan legal, plus
satu lagi), lalu berhenti di captcha tanpa menyentuh tombol submit.

Agent berhenti sendiri kalau:

- ada captcha
- ada kolom wajib yang jawabannya belum ada
- form tidak berubah setelah diklik, tanda langkahnya mentok

Kolom yang belum terjawab dicatat, bukan dikarang. Isi sekali, dipakai seterusnya:

```bash
lamarin answer list                        # daftar lubang + perintah siap salin
lamarin answer set "notice period" "1 bulan"
lamarin answer set "NIK" "3201..."         # hanya kalau allow_sensitive = true
```

Pertanyaan esai dijawab model hanya kalau `llm.provider` aktif dan profil punya
`highlights`. Tanpa itu esai masuk daftar lubang, karena mengarang pengalaman
lebih buruk daripada berhenti.

Kolom sensitif (NIK, NPWP, rekening, tinggi badan, gaji sekarang) dilewati
sepenuhnya kecuali kamu menyalakan `allow_sensitive`.

### Gerakan

Bukan scroll per layar. Tiap kolom disentuh sendiri: elemen dibawa ke tengah layar
dalam langkah 90 sampai 200 px, kursor jalan ke titik acak di dalam kotak, baru
diketik per karakter. Setelah beberapa kolom ada geseran kecil tanpa tujuan, seperti
orang menyesuaikan posisi baca.

Terukur di form GitLab: 42 geseran, delta antara -43 dan 197 px, median 115 px,
nol geseran di atas 300 px. Satu layar penuh di jendela 900 px akan muncul sebagai
lompatan 800 px, dan itu tidak ada lagi.

## Mode lamar

`manual` buka halamannya saja. `assisted` jalankan agent sampai halaman terakhir,
submit tetap kamu. `auto` submit sendiri, butuh `auto_ack = true` di config, dan
hanya jalan kalau tidak ada captcha dan tidak ada kolom yang menganggur.

Auto tidak tersedia untuk Jobstreet dan LinkedIn. Bukan karena belum sempat:
quick apply Jobstreet butuh sesi login yang gampang diblokir, dan Easy Apply
otomatis di LinkedIn adalah alasan paling cepat akun kena batas permanen.

## Profil browser dan mesin

Setiap portal punya profil sendiri di `~/.config/lamarin/profiles/<portal>`, terpisah
dari Chrome yang kamu pakai sehari-hari. Login sekali per portal, sesi tersimpan di
profil itu, dan lamarin tidak pernah membaca isi cookie-nya.

```bash
lamarin login kalibrr          # buka profil kalibrr, login manual, Enter
lamarin config path            # lihat lokasi profil dan secrets
```

Dua mesin tersedia:

```bash
# Camoufox: Firefox yang sudah ditambal fingerprint-nya
pip install -e ".[camoufox]" && python -m camoufox fetch
LAMARIN_BROWSER=camoufox lamarin login glints
```

Pengaturan permanen ditulis di `~/.config/lamarin/secrets.env` (chmod 600), bukan di
repo. Isinya cuma nama variabel:

```
LAMARIN_BROWSER=camoufox
LAMARIN_CHROME=/usr/bin/google-chrome
OPENAI_API_KEY=
```

Yang benar-benar diperiksa, bukan diasumsikan: di dua mesin itu `navigator.webdriver`
bernilai `false`, UA dan timezone cocok dengan mesin ini (`Asia/Jakarta`), dan Camoufox
dijalankan dengan identitas Linux supaya tidak ada tanda "UA bilang Windows tapi canvas
Linux".

Yang tidak dijanjikan: captcha tetap muncul, dan akun yang perilakunya aneh tetap bisa
dibatasi. Camoufox mengurangi sidik jari yang mencolok, bukan menghapus semua gerbang.

## Skenario yang sudah dipetakan

Diuji dengan `lamarin probe <id>` pada lowongan sungguhan, tanpa submit.

| portal | hasil tanpa login | catatan |
|---|---|---|
| kalibrr | perlu login | modal "apply with a Kalibrr account" muncul setelah Apply Now |
| glints | tidak ada form | halaman lowongan tidak punya input sama sekali, lamaran lewat aplikasi |
| dealls | halaman mati | `/loker/<slug>` dialihkan ke host yang balas 403, app-first |
| jobstreet | perlu login | quick apply langsung ke Google SSO milik SEEK |
| linkedin | perlu login | halaman lowongan logged-out memunculkan auth wall |
| ats | form jalan | 10 kolom terisi di Greenhouse, berhenti di reCAPTCHA |

Artinya: lima portal butuh akun, ATS tidak butuh apa pun. Setelah login, jalankan
`lamarin probe <id>` lagi untuk melihat form aslinya.

## Batas bawaan

`never_submit` menyala secara default: agent tidak pernah menekan tombol kirim,
walaupun `--mode auto` diminta. Untuk mengizinkan sekali, tambahkan `--submit`.

Kuota 20 lamaran per hari dan 6 per jam per portal, jam tenang 22:00 sampai
07:00, jeda acak antar lamaran, dan peluang 8 persen melewati lowongan yang
bahkan sudah lolos skor. Semua bisa diubah di `~/.config/lamarin/config.toml`.

## Yang tidak pernah masuk repo

Config, sesi Chrome, database, surat, dan CSV semuanya di luar repo:
`~/.config/lamarin` dan `~/.local/share/lamarin`. Kunci API dibaca dari variabel
environment, tidak pernah ditulis ke config.

```bash
lamarin doctor     # scan tree, keluar non-zero kalau ada kredensial atau data pribadi
```

Hook pre-commit dan CI menjalankan pemeriksaan yang sama, jadi commit yang
membawa token atau nomor telepon tertahan sebelum sampai ke GitHub.

## Tes

```bash
pytest
ruff check src tests
```

## Rencana

Yang belum ada dan sudah terverifikasi ada di [issues](https://github.com/lamarindev/lamarin/issues),
masing-masing dengan kriteria selesai. Yang paling menentukan: lima kolom config yang belum
dipakai, deadline lowongan yang dibuang, dan lamaran ke lowongan yang kamu temukan sendiri.

## Lisensi

MIT.
