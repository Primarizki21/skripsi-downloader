# Skripsi Downloader
Unduh flipbook dari repositori UNAIR (`ir.unair.ac.id`) lalu ubah menjadi **PDF yang bisa dicari** dan **DOCX yang bisa diedit**.

- Gambar halaman diunduh paralel (async) dengan retry.
- Teks OCR dari flipbook ditanam tak terlihat di PDF → bisa di-*search* dan di-*copy*.
- Teks yang sama disusun per halaman ke DOCX dengan penanda `[Halaman N]`.
- Bookmark/chapter flipbook otomatis jadi daftar isi PDF dan heading DOCX.

## Kebutuhan

- Python 3.12+
- [uv](https://docs.astral.sh/uv/) (disarankan) **atau** pip

## Instalasi

Dengan uv:

```bash
uv sync
```

Dengan pip:

```bash
python -m venv .venv
source .venv/bin/activate
pip install httpx img2pdf pymupdf python-docx tqdm
```

## Cara pakai

```bash
uv run main.py <target> [opsi]
```

`<target>` bisa berupa **URL flipbook lengkap** atau **hash** koleksinya saja:

```bash
# URL lengkap (index.html boleh ikut)
uv run main.py "https://ir.unair.ac.id/uploaded_files/temporary/DigitalCollection/ABC123/index.html" -o skripsi

# hash saja, prefix URL ditambahkan otomatis
uv run main.py ABC123 -o skripsi
```

### Mendapatkan target

1. Buka flipbook skripsi di browser.
2. Salin URL dari address bar. Bentuknya seperti  
   `https://ir.unair.ac.id/uploaded_files/temporary/DigitalCollection/<HASH>/index.html`.
3. Pakai URL itu apa adanya, atau cukup `<HASH>`-nya.

### Opsi

| Opsi | Default | Keterangan |
|------|---------|------------|
| `target` | — | URL flipbook atau hash koleksi (wajib) |
| `-o`, `--output` | `skripsi` | Nama dasar file output |
| `-f`, `--format` | `both` | `pdf`, `docx`, `both`, atau `auto` |
| `-p`, `--pages` | `0` | Timpa jumlah halaman (0 = deteksi otomatis) |
| `-c`, `--concurrency` | `10` | Jumlah unduhan paralel |
| `--save-images` | mati | Simpan juga JPEG mentah ke `images/` |

Pada `--format auto`, DOCX dipilih jika `--output` berakhiran `.docx`; selain itu `both`.

### Contoh

```bash
# keduanya (default)
uv run main.py ABC123 -o skripsi

# hanya PDF yang bisa dicari
uv run main.py ABC123 -f pdf

# hanya DOCX
uv run main.py ABC123 -f docx -o skripsi.docx

# unduhan lambat / server membatasi → kurangi concurrency
uv run main.py ABC123 -c 3

# jumlah halaman tidak terdeteksi → tentukan manual
uv run main.py ABC123 -p 120
```

## Output

| File | Isi |
|------|-----|
| `skripsi.pdf` | Halaman gambar + lapisan teks tak terlihat, daftar isi dari bookmark |
| `skripsi.docx` | Teks per halaman, `[Halaman N]`, heading bab/sub-bab |
| `images/*.jpg` | Hanya jika `--save-images` |

File hasil (`*.pdf`, `*.docx`, `images/`) sudah di-`.gitignore`.

## Batasan

- Hanya bekerja pada flipbook bertipe Flip PDF Viewer yang punya `mobile/javascript/config.js` dan `search_config.js`.
- DOCX butuh teks OCR dari flipbook. Jika flipbook tidak menyediakan teks, DOCX dilewati dengan peringatan; PDF tetap dibuat.
- Filter watermark di `clean_page_lines()` saat ini disetel untuk watermark perpustakaan dan judul skripsi contoh. Sesuaikan polanya untuk dokumen lain.
- Verifikasi sertifikat TLS dimatikan (`verify=False`) sesuai perilaku server repositori.

## Troubleshooting

| Gejala | Solusi |
|--------|--------|
| `Could not determine total page count` | Isi `-p <jumlah halaman>` |
| Unduhan gagal / macet | Turunkan `-c` (mis. `-c 3`), ulangi |
| DOCX kosong | Flipbook tidak punya data OCR — tidak ada teks yang bisa diekstrak |
| URL salah | Pastikan URL mengarah ke folder `DigitalCollection/<HASH>/` |
