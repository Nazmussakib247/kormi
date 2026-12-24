"""Takes the text out of one file. Runs as a separate process, because files from strangers can be broken on purpose.

Reads the file from standard input and writes a list of pages as JSON.
"""

import io
import json
import re
import sys
import zipfile

MAX_PAGES = 400
MAX_TEXT = 2_000_000
MAX_UNPACKED = 100_000_000


class Problem(Exception):
    pass


def old_bangla(names):
    """SutonnyMJ and its family store Bangla as English letters, so the text comes out as nonsense."""
    if any(n.rstrip().upper().endswith("MJ") for n in names):
        raise Problem("This file uses an old Bangla font (Bijoy, SutonnyMJ). Convert it to Unicode first.")


SIGN = re.compile("[\u0981-\u0983\u09bc\u09be-\u09cd\u09d7\u09fe]")
BANGLA = re.compile("[\u0980-\u09ff]")


def page_text(page):
    """The text of one page.

    In many Bangla PDFs the reader sees gaps inside words, because ি and ে are drawn before their letter,
    and the letter itself is stored without text. Those gaps are measured again here and closed when they are not real.
    """
    import pypdfium2.raw as raw

    view = page.get_textpage()
    count = view.count_chars()
    chars = [chr(raw.FPDFText_GetUnicode(view, i) or 32) for i in range(count)]
    fonts = set()
    for i in range(0, count, 40):
        size = raw.FPDFText_GetFontInfo(view, i, None, 0, None)
        name = raw.ctypes.create_string_buffer(max(size, 1))
        raw.FPDFText_GetFontInfo(view, i, name, size, None)
        fonts.add(name.value.decode("utf-8", "replace"))

    address = lambda item: raw.ctypes.addressof(item.contents)
    speaking, silent = set(), []
    if any(BANGLA.match(c) for c in chars):
        speaking = {address(o) for o in (raw.FPDFText_GetTextObject(view, i) for i in range(count)) if o}
        silent = [o.get_bounds() for o in page.get_objects(filter=[raw.FPDF_PAGEOBJ_TEXT]) if address(o.raw) not in speaking]

    def joined(i):
        return SIGN.match(chars[i]) or (i and chars[i - 1] == "\u09cd")

    kept = []
    for i, c in enumerate(chars):
        if c == " " and 0 < i < count - 1 and BANGLA.match(chars[i - 1]) and BANGLA.match(chars[i + 1]) and raw.FPDFText_IsGenerated(view, i) == 1:
            first, last = i - 1, i + 1
            while first and joined(first) and BANGLA.match(chars[first - 1]):
                first -= 1
            while last < count - 1 and BANGLA.match(chars[last + 1]) and joined(last + 1):
                last += 1
            right = max(view.get_charbox(k)[2] for k in range(first, i))
            bottom, top = view.get_charbox(i - 1)[1::2]
            left = min(view.get_charbox(k)[0] for k in range(i + 1, last + 1))
            for box in silent:
                if box[1] < top and box[3] > bottom and right - 3 < box[0] < left:
                    right = max(right, box[2])
            if left - right < 0.1 * raw.FPDFText_GetFontSize(view, i - 1):
                continue
        kept.append(c)
    return "".join(kept).replace("\r\n", "\n"), fonts


def pdf(data):
    import pypdfium2 as reader

    try:
        book = reader.PdfDocument(data)
        if len(book) > MAX_PAGES:
            raise Problem(f"This PDF has more than {MAX_PAGES} pages. Split it.")
        read = [page_text(page) for page in book]
    except reader.PdfiumError as e:
        if "password" in str(e).lower():
            raise Problem("This PDF has a password. Save a copy without it.") from e
        raise Problem("This PDF is damaged and cannot be read.") from e
    old_bangla({font for _, fonts in read for font in fonts})
    pages = [text for text, _ in read]
    if sum(len(p.strip()) for p in pages) < 20:
        raise Problem("This PDF is a scan, a picture of the pages. It has no text to read.")
    return pages


def docx(data):
    import docx as word
    from docx.table import Table

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
                raise Problem("This file is too large when it is unpacked.")
        document = word.Document(io.BytesIO(data))
    except (zipfile.BadZipFile, KeyError, ValueError) as e:
        raise Problem("This is not a Word file that can be read. Save it as .docx again.") from e
    old_bangla({v for r in document.element.iter("{*}rFonts") for v in r.attrib.values()})
    lines = []
    for block in document.iter_inner_content():
        if isinstance(block, Table):
            for row in block.rows:
                cells = []
                for cell in row.cells:
                    if not cells or cell.text != cells[-1]:
                        cells.append(cell.text.strip())
                lines.append(" | ".join(cells))
        else:
            lines.append(block.text)
    return ["\n".join(lines)]


def plain(data):
    try:
        return [data.decode("utf-8-sig")]
    except UnicodeDecodeError:
        raise Problem("This text file is not saved as UTF-8.")


def limit_memory():
    try:
        import resource
    except ImportError:
        return  # Windows has no such limit
    resource.setrlimit(resource.RLIMIT_AS, (1_500_000_000, 1_500_000_000))


def main():
    limit_memory()
    try:
        pages = {"pdf": pdf, "docx": docx, "txt": plain, "md": plain}[sys.argv[1]](sys.stdin.buffer.read())
        pages = [p.replace("\x00", "") for p in pages]
        if not any(p.strip() for p in pages):
            raise Problem("There is no text in this file.")
        if sum(map(len, pages)) > MAX_TEXT:
            raise Problem("This file has too much text. Split it.")
        answer = {"pages": pages}
    except Problem as e:
        answer = {"problem": str(e)}
    sys.stdout.buffer.write(json.dumps(answer).encode())


if __name__ == "__main__":
    main()
