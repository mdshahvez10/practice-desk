"""Extract text and page-relative anchors. Rendered pages and anchors share one orientation."""

import io
import re
from functools import lru_cache
from statistics import median

import pdfplumber
import pypdfium2 as pdfium
from PIL import Image, ImageOps

from .db import MAX_PAGES


class Unreadable(ValueError):
    pass


def union(boxes):
    return [round(op(b[i] for b in boxes), 5) for i, op in enumerate((min, min, max, max))]


def group_lines(words, w, h, scanned=False):
    """Group by baseline and split cells at wide gaps. OCR already yields cell-like spans."""
    lines = []
    for word in sorted(words, key=lambda item: (item[0][1] + item[0][3]) / 2):
        x, y, r, b = word[0]
        if not lines or abs((y + b) / 2 - lines[-1][0]) > 0.45 * (b - y):
            lines.append([(y + b) / 2, []])
        lines[-1][1].append(word)
    out = []
    for _, row in lines:
        row.sort(key=lambda word: word[0][0])
        cells, starts, scores = [], [], []
        right = 0
        for (x, y, r, b), text, score in row:
            if cells and x - right < (b - y) * (0.35 if scanned else 0.88):
                cells[-1] += " " + text
            else:
                cells.append(text)
                starts.append(round(max(0, min(x / w, 1)), 5))
            right = r
            scores.append(score)
        box = union([word[0] for word in row])
        box = [round(min(1, max(0, p / size)), 5) for p, size in zip(box, [w, h, w, h], strict=True)]
        text = " | ".join(cells)
        if text.strip():
            line = dict(text=text, box=box, confidence=round(min(scores), 3))
            if len(cells) > 1 and all("|" not in cell for cell in cells):
                line["column_starts"] = starts
            out.append(line)
    return out


def digital(page):
    words = [
        ([i["x0"], i["top"], i["x1"], i["bottom"]], i["text"], 1.0)
        for i in page.extract_words(x_tolerance=1.4, y_tolerance=2)
    ]
    return group_lines(words, page.width, page.height)


@lru_cache(maxsize=1)
def engine():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)


def spaces(txt):
    import wordninja

    # Keep case, digits and identifier characters intact. Only insert spaces.
    txt = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", txt)
    txt = re.sub(r"(?<=:)(?=[a-zA-Z])", " ", txt)
    txt = re.sub(r"\b[A-Z]?[a-z]{9,}\b", lambda m: " ".join(wordninja.split(m[0])), txt)
    return re.sub(r"(?<=\d)(?=(?:EA|KG|PCS|PAIR|M)\b)", " ", txt)


def deskew(img):
    import cv2
    import numpy as np

    arr = np.asarray(img.convert("L"))
    h, w = arr.shape
    # Estimate dominant orientation from long rules, then fine skew from near-horizontal lines.
    edges = cv2.Canny(arr, 65, 170)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 720, 90, minLineLength=min(w, h) * 0.27, maxLineGap=10)
    angles = []
    if lines is not None:
        for x, y, r, b in lines.reshape(-1, 4):
            angles.append((np.degrees(np.arctan2(b - y, r - x)) + 90) % 180 - 90)
    if angles and sum(abs(a) > 80 for a in angles) > len(angles) * 0.6:
        img = img.transpose(Image.Transpose.ROTATE_270)
        angles = [(a % 180) - 90 for a in angles]
    fine = [a for a in angles if abs(a) < 6]
    if fine and abs(median(fine)) > 0.14:
        img = img.rotate(float(median(fine)), resample=Image.Resampling.BICUBIC, fillcolor="white")
    return img


def blue_regions(img):
    """Locate colored ink independently of text detection, including crossed-out marks."""
    import cv2
    import numpy as np

    rgb = np.asarray(img).astype("int16")
    mask = ((rgb[:, :, 2] - rgb[:, :, 0] > 55) & (rgb[:, :, 0] < 155)).astype("uint8")
    h, w = mask.shape
    joined = cv2.dilate(mask, np.ones((max(3, h // 115), max(6, w // 30)), np.uint8))
    contours, _ = cv2.findContours(joined, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        x, y, width, height = cv2.boundingRect(contour)
        if width > w * 0.045 and height < h * 0.1 and mask[y : y + height, x : x + width].sum() > 24:
            yield [x / w, y / h, (x + width) / w, (y + height) / h]


def ink_text(img, box):
    """Second pass on unrecognized colored annotations, removing underlying gray print."""
    import numpy as np

    bounds = [int(z * sz) for z, sz in zip(box, img.size * 2, strict=True)]
    region = np.asarray(img.crop(bounds)).astype("int16")
    blue = np.clip((region[:, :, 2] - region[:, :, 0] - 28) * 5, 0, 255).astype("uint8")
    raw, _ = engine()(Image.fromarray(255 - blue).convert("RGB"), use_cls=False, text_score=0.30)
    if not raw:
        return "[Unresolved ink mark]", 0
    spans = sorted(raw, key=lambda x: x[0][0][0])
    return " ".join(spaces(s) if score >= 0.90 else "[Unclear]" for _, s, score in spans), round(
        min(s[2] for s in spans), 3
    )


def ocr(img, *, straighten=True):
    if straighten:
        img = deskew(img)
    raw, _ = engine()(img, text_score=0.28, use_cls=False)
    if not raw:
        return img, []
    words = []
    for coords, text, score in raw:
        x, y = zip(*coords, strict=True)
        reading = spaces(text) if score >= 0.65 and text.strip() else "[Unclear]"
        words.append(([min(x), min(y), max(x), max(y)], reading, score))
    lines = group_lines(words, *img.size, scanned=True)
    extra = 0
    for box in blue_regions(img):
        x, y, r, b = box
        overlaps = [
            line
            for line in lines
            if min(line["box"][2], r) > max(line["box"][0], x)
            and y < (line["box"][1] + line["box"][3]) / 2 < b
        ]
        if overlaps:
            for line in overlaps:
                line["ink"] = True
        else:
            text, score = "[Unresolved ink mark]", 0
            if extra < 3 and r - x > 0.15:
                text, score = ink_text(img, box)
                extra += 1
            lines.append(dict(box=box, text=text, confidence=score, ink=True))
    return img, sorted(lines, key=lambda line: line["box"][1])


def mixed_lines(img, lines, regions):
    """OCR raster insets at their natural orientation and map each box back to the PDF page."""
    import numpy as np

    digital_boxes = [line["box"] for line in lines]
    for bounds in regions:
        left, top, right, bottom = bounds
        crop = img.crop(tuple(round(v * n) for v, n in zip(bounds, img.size * 2, strict=True)))
        if min(crop.size) < 15 or np.asarray(crop.convert("L")).std() < 2:
            continue
        _, scanned = ocr(crop, straighten=False)
        if not scanned and (right - left) * (bottom - top) > 0.1:
            lines.append(dict(text="[Image region needs review]", box=bounds, confidence=0))
        for item in scanned:
            x, y, r, b = item["box"]
            x, r = left + x * (right - left), left + r * (right - left)
            y, b = top + y * (bottom - top), top + b * (bottom - top)
            if any(min(r, t) > max(x, lft) and min(b, d) > max(y, u) for lft, u, t, d in digital_boxes):
                continue
            item["box"] = [round(v, 5) for v in (x, y, r, b)]
            if "column_starts" in item:
                item["column_starts"] = [left + v * (right - left) for v in item["column_starts"]]
            lines.append(item)
    lines.sort(key=lambda item: (item["box"][1], item["box"][0]))


def read_pages(data, mime):
    if mime != "application/pdf":
        try:
            with Image.open(io.BytesIO(data)) as im:
                if im.format not in ("PNG", "JPEG") or Image.MIME[im.format] != mime:
                    raise Unreadable("Image content does not match the extension.")
                if im.width * im.height > 20_000_000 or max(im.size) > 12000:
                    raise Unreadable("Image exceeds 20 megapixels or 12,000 pixels per side.")
                img = ImageOps.exif_transpose(im).convert("RGB")
                img.thumbnail((2100, 2100))
        except Unreadable:
            raise
        except Exception as exc:
            raise Unreadable("Cannot open this image. Check its format or export it again.") from exc
        img, lines = ocr(img)
        yield img, lines, "ocr"
        return
    try:
        pdf = pdfium.PdfDocument(data)
        text_pdf = pdfplumber.open(io.BytesIO(data))
    except Exception as exc:
        raise Unreadable("Unreadable or encrypted PDF. Upload a valid, unlocked copy.") from exc
    with pdf, text_pdf:
        if not 1 <= len(pdf) <= MAX_PAGES:
            raise Unreadable(f"PDF must contain 1–{MAX_PAGES} pages.")
        for n in range(len(pdf)):
            pg = pdf[n]
            w, h = pg.get_size()
            if min(w, h) < 10 or max(w, h) > 14400:
                raise Unreadable("Invalid or unusually large PDF page size.")
            layer = text_pdf.pages[n]
            if len(layer.chars) > 40000:
                raise Unreadable(f"Page {n + 1} exceeds the text capacity.")
            lines = digital(layer)
            regions = [
                [max(0, i["x0"] / w), max(0, i["top"] / h), min(1, i["x1"] / w), min(1, i["bottom"] / h)]
                for i in layer.images
                if i["width"] * i["height"] >= 0.015 * w * h
            ]
            regions = [box for box in regions if box[2] > box[0] and box[3] > box[1]]
            if len(regions) > 6 or any((r - x) * (b - y) > 0.80 for x, y, r, b in regions):
                regions = [[0, 0, 1, 1]]
            scan = not lines or bool(regions)
            scale = min(2.2, 2100 / max(w, h)) if scan else min(2.0, 1650 / max(w, h))
            img = pg.render(scale=scale).to_pil().convert("RGB")
            pg.close()
            layer.close()
            method = "text"
            if scan:
                if lines:
                    mixed_lines(img, lines, regions)
                    method = "mixed"
                else:
                    img, lines = ocr(img)
                    method = "ocr"
            yield img, lines, method


def transcribe(data, mime):
    pages, previews = [], []
    for n, (img, lines, method) in enumerate(read_pages(data, mime), 1):
        buf = io.BytesIO()
        img.thumbnail((1650, 1650))
        img.save(buf, format="JPEG", quality=87)
        previews.append(buf.getvalue())
        pages.append(
            dict(number=n, method=method, lines=lines, text="\n".join(line["text"] for line in lines))
        )
    if not any(
        line["confidence"] >= 0.65 and any(ch.isalnum() for ch in line["text"])
        for p in pages
        for line in p["lines"]
    ):
        raise Unreadable("No readable text found. Try a clearer scan.")
    return pages, previews
