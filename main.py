import argparse
import asyncio
import io
import re
import sys
from pathlib import Path

import httpx
import img2pdf
import pymupdf
from docx import Document
from tqdm.asyncio import tqdm_asyncio

UNAIR_BASE = "https://ir.unair.ac.id/uploaded_files/temporary/DigitalCollection"


def resolve_base_url(target: str) -> str:
    target = target.strip()
    if not target.startswith("http://") and not target.startswith("https://"):
        return f"{UNAIR_BASE}/{target}/"
    target = target.split("#", 1)[0].split("?", 1)[0]
    if target.endswith(".html"):
        target = target.rsplit("/", 1)[0]
    return target if target.endswith("/") else f"{target}/"


# ponytail: target resolution check
assert resolve_base_url("ABC") == f"{UNAIR_BASE}/ABC/"
assert resolve_base_url("https://ir.unair.ac.id/path/index.html") == "https://ir.unair.ac.id/path/"
assert resolve_base_url("https://ir.unair.ac.id/path/index.html?a=1#b") == "https://ir.unair.ac.id/path/"
assert resolve_base_url("https://ir.unair.ac.id/opac/x?prodiId=357") == "https://ir.unair.ac.id/opac/x/"


async def fetch_config(client: httpx.AsyncClient, base_url: str) -> dict:
    url = f"{base_url}mobile/javascript/config.js"
    res = await client.get(url)
    res.raise_for_status()
    text = res.text

    all_pages = [int(x) for x in re.findall(r"totalPageCount\s*[:=]\s*(\d+)", text)]
    total_pages = all_pages[-1] if all_pages else 0
    if total_pages == 0 and any(p > 0 for p in all_pages):
        total_pages = [p for p in all_pages if p > 0][-1]

    img_paths = re.findall(r'normalPath\s*[:=]\s*["\']([^"\']+)["\']', text)
    img_path = img_paths[-1] if img_paths else "files/mobile/"

    title = "Flipbook Skripsi"
    titles = re.findall(r'bookTitle\s*[:=]\s*["\']([^"\']+)["\']', text)
    for t in reversed(titles):
        if t and t not in ("FLIPBUILDER", "Demo created by Flip PDF"):
            title = t
            break

    return {"total_pages": total_pages, "img_path": img_path, "title": title}


async def fetch_bookmarks(client: httpx.AsyncClient, base_url: str) -> list[tuple[str, int]]:
    url = f"{base_url}mobile/javascript/bookmark_config.js"
    try:
        res = await client.get(url)
        if res.status_code == 200:
            return [
                (c, int(p))
                for c, p in re.findall(r'caption:\s*"([^"]+)",\s*page:\s*"(\d+)"', res.text)
            ]
    except Exception:
        pass
    return []


async def fetch_search_text(client: httpx.AsyncClient, base_url: str) -> list[str]:
    url = f"{base_url}mobile/javascript/search_config.js"
    try:
        res = await client.get(url)
        if res.status_code == 200:
            m = re.search(r"var\s+textForPages\s*=\s*\[(.*)\];", res.text, re.DOTALL)
            if m:
                return re.findall(r"\"((?:[^\"\\]|\\.)*)\"", m.group(1))
    except Exception:
        pass
    return []


def clean_page_lines(raw_text: str) -> list[str]:
    t = raw_text.replace(r"\"", '"').replace(r"\/", "/")
    # Split on line breaks or 5+ spaces (indentations/columns in OCR text)
    chunks = [re.sub(r" +", " ", c.strip()) for c in re.split(r"\s{5,}|\n", t) if c.strip()]
    cleaned = []
    for c in chunks:
        # Strip running watermarks, headers, and footers
        if re.match(r"^IR\s*-\s*PERPUSTAKAAN\s+UNIVERSITAS\s+AIRLANGGA", c, re.IGNORECASE):
            continue
        if re.search(r"SKRIPSI\s+PREDIKSI\s+HARGA", c, re.IGNORECASE):
            continue
        if c in ("SKRIPSI", "PREDIKSI HARGA EMAS...", "PREDIKSI HARGA EMAS PT ANEKA TAMBANG TBK"):
            continue
        if re.search(r"ANINDYA\s+PUTRI\s+INDRA\s+IMANI", c, re.IGNORECASE):
            continue
        cleaned.append(c)
    return cleaned


async def download_page(
    client: httpx.AsyncClient,
    url: str,
    page_num: int,
    semaphore: asyncio.Semaphore,
    retries: int = 3,
) -> tuple[int, bytes]:
    async with semaphore:
        for attempt in range(retries):
            try:
                res = await client.get(url)
                if res.status_code == 200:
                    return page_num, res.content
            except Exception:
                if attempt == retries - 1:
                    raise
                await asyncio.sleep(0.5 * (attempt + 1))
        raise RuntimeError(f"Failed to fetch {url}")


async def download_all(
    base_url: str,
    img_path: str,
    total_pages: int,
    concurrency: int = 10,
) -> list[bytes]:
    semaphore = asyncio.Semaphore(concurrency)
    limits = httpx.Limits(max_connections=concurrency + 5, max_keepalive_connections=concurrency)

    async with httpx.AsyncClient(verify=False, limits=limits, timeout=30.0) as client:
        tasks = [
            download_page(client, f"{base_url}{img_path}{i}.jpg", i, semaphore)
            for i in range(1, total_pages + 1)
        ]
        results = await tqdm_asyncio.gather(*tasks, desc="Downloading pages")
        results.sort(key=lambda x: x[0])
        return [content for _, content in results]


def build_searchable_pdf(
    images: list[bytes],
    pages_text: list[str],
    output_path: Path,
    bookmarks: list[tuple[str, int]],
    title: str = "",
) -> None:
    raw_pdf = img2pdf.convert(images)
    doc = pymupdf.open(stream=raw_pdf, filetype="pdf")

    # Overlay invisible OCR text on each page for search/copy
    for i, page in enumerate(doc):
        if i < len(pages_text):
            lines = clean_page_lines(pages_text[i])
            if lines:
                page_text = "\n".join(lines)
                page.insert_textbox(page.rect, page_text, fontsize=10, render_mode=3)

    if bookmarks:
        toc = [[1, caption, page_num] for caption, page_num in bookmarks if page_num <= len(doc)]
        doc.set_toc(toc)

    if title:
        doc.set_metadata({"title": title})

    doc.save(output_path)
    doc.close()


def build_docx(
    pages_text: list[str],
    output_path: Path,
    bookmarks: list[tuple[str, int]],
    title: str = "",
) -> None:
    doc = Document()
    if title:
        doc.add_heading(title, level=0)

    bm_map = {page: caption for caption, page in bookmarks}

    for idx, raw in enumerate(pages_text, 1):
        if idx in bm_map:
            doc.add_heading(bm_map[idx], level=1)

        lines = clean_page_lines(raw)
        if not lines:
            continue

        p_mark = doc.add_paragraph()
        run = p_mark.add_run(f"[Halaman {idx}]")
        run.italic = True

        cur_para = []
        for line in lines:
            # Detect section heading or number
            if re.match(r"^(BAB\s+[IVXLCDM]+|[0-9]+\.[0-9]+|[A-Z\s]{4,}$)", line):
                if cur_para:
                    doc.add_paragraph(" ".join(cur_para))
                    cur_para = []
                p = doc.add_paragraph()
                p.add_run(line).bold = True
            else:
                cur_para.append(line)

        if cur_para:
            doc.add_paragraph(" ".join(cur_para))

    doc.save(output_path)


async def main_async(args: argparse.Namespace) -> None:
    base_url = resolve_base_url(args.target)
    if re.search(r"/opac\b", base_url):
        sys.exit(
            "Error: itu halaman OPAC (daftar/detail katalog), bukan flipbook.\n"
            "Buka halaman detail skripsi -> klik 'Baca Online' -> salin URL flipbook dari address bar."
        )
    print(f"Target URL: {base_url}")

    async with httpx.AsyncClient(verify=False, timeout=15.0) as client:
        try:
            cfg = await fetch_config(client, base_url)
        except httpx.HTTPStatusError as e:
            sys.exit(
                f"Error: tidak menemukan config flipbook di {base_url} (HTTP {e.response.status_code}).\n"
                "Pastikan URL folder DigitalCollection/<hash>/ benar dan kontennya bisa diakses."
            )
        bookmarks = await fetch_bookmarks(client, base_url)
        pages_text = await fetch_search_text(client, base_url)

    total_pages = args.pages or cfg["total_pages"] or len(pages_text)
    if total_pages <= 0:
        sys.exit("Error: Could not determine total page count. Pass --pages manually.")

    print(f"Total pages: {total_pages}")
    if bookmarks:
        print(f"Found {len(bookmarks)} bookmarks/chapters.")

    out_path = Path(args.output)
    fmt = args.format.lower()
    if fmt == "auto":
        fmt = "docx" if out_path.suffix.lower() == ".docx" else "both"

    # Build DOCX
    if fmt in ("docx", "both"):
        docx_path = out_path if out_path.suffix.lower() == ".docx" else out_path.with_suffix(".docx")
        print(f"Building DOCX: {docx_path}...")
        if pages_text:
            build_docx(pages_text, docx_path, bookmarks, cfg["title"])
            print(f"Done! DOCX saved to {docx_path} ({docx_path.stat().st_size / 1024:.1f} KB)")
        else:
            print("Warning: No text found. Skipping DOCX.")

    # Build PDF (searchable sandwich PDF)
    if fmt in ("pdf", "both"):
        pdf_path = out_path if out_path.suffix.lower() == ".pdf" else out_path.with_suffix(".pdf")
        images = await download_all(base_url, cfg["img_path"], total_pages, args.concurrency)

        if args.save_images:
            img_dir = Path("images")
            img_dir.mkdir(exist_ok=True)
            for i, img in enumerate(images, 1):
                (img_dir / f"{i}.jpg").write_bytes(img)
            print(f"Saved {len(images)} images to images/")

        print(f"Building searchable PDF: {pdf_path}...")
        build_searchable_pdf(images, pages_text, pdf_path, bookmarks, cfg["title"])
        print(f"Done! Searchable PDF saved to {pdf_path} ({pdf_path.stat().st_size / 1024 / 1024:.2f} MB)")


def main():
    parser = argparse.ArgumentParser(description="Download and extract UNAIR flipbook to searchable PDF and DOCX")
    parser.add_argument("target", help="Flipbook URL or hash")
    parser.add_argument("-o", "--output", default="skripsi", help="Output base filename (default: skripsi)")
    parser.add_argument("-f", "--format", choices=["auto", "pdf", "docx", "both"], default="both", help="Format: pdf, docx, or both (default: both)")
    parser.add_argument("-p", "--pages", type=int, default=0, help="Override total pages count")
    parser.add_argument("-c", "--concurrency", type=int, default=10, help="Download concurrency")
    parser.add_argument("--save-images", action="store_true", help="Also save raw page JPEG files")

    args = parser.parse_args()
    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
