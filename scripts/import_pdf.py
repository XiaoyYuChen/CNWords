# -*- coding: utf-8 -*-
"""解析小学语文词语表 PDF（黑字常规词 / 红字补充词）并输出册 JSON。"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
BOOKS_DIR = ROOT / "data" / "books"

CN_DIGITS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
CIRCLED_RE = re.compile(r"^[\u2460-\u2473\u3251-\u325f\u32b1-\u32bf]")
YARD_RE = re.compile(r"^语文园地([一二三四五六七八九十]+)$")
HEAD_RE = re.compile(r"^(\d+)\s*(.+)$")


def circled_no(n: int) -> str:
    """把课文序号转成圈号字符，便于页面统一展示。"""
    if 1 <= n <= 20:
        return chr(0x2460 + n - 1)
    if 21 <= n <= 35:
        return chr(0x3251 + n - 21)
    if 36 <= n <= 50:
        return chr(0x32B1 + n - 36)
    return str(n)
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
SKIP_KEYWORDS = ("词语表", "班级", "姓名", "硬笔书法", "第", "页共")


def cn_num(text: str) -> int:
    if text in CN_DIGITS:
        return CN_DIGITS[text]
    if text.startswith("十"):
        return 10 + CN_DIGITS.get(text[1:], 0)
    if "十" in text:
        tens, ones = text.split("十", 1)
        return CN_DIGITS.get(tens, 1) * 10 + (CN_DIGITS.get(ones, 0) if ones else 0)
    return CN_DIGITS.get(text, 0)


def get_rows(page: pymupdf.Page):
    """把页面上 28pt 左右的黑/红文字按行聚类，行内按 x 排序。"""
    spans = []
    data = page.get_text("dict")
    for block in data.get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = span.get("text", "")
                if not text.strip():
                    continue
                if abs(span.get("size", 0) - 28) > 1.5:
                    continue
                color = int(span.get("color", 0))
                if color not in (0x000000, 0xFF0000):
                    continue
                spans.append({
                    "text": text,
                    "color": color,
                    "x": float(span["bbox"][0]),
                    "y": float(span["bbox"][1]),
                    "y2": float(span["bbox"][3]),
                    "cy": float((span["bbox"][1] + span["bbox"][3]) / 2),
                })
    spans.sort(key=lambda s: (s["cy"], s["x"]))
    rows = []
    for span in spans:
        if rows and abs(span["cy"] - rows[-1]["cy"]) <= 5:
            rows[-1]["spans"].append(span)
            rows[-1]["cy"] = sum(s["cy"] for s in rows[-1]["spans"]) / len(rows[-1]["spans"])
        else:
            rows.append({"cy": span["cy"], "spans": [span]})
    for row in rows:
        row["spans"].sort(key=lambda s: s["x"])
        row["text"] = " ".join(s["text"].strip() for s in row["spans"] if s["text"].strip()).strip()
    rows.sort(key=lambda r: r["cy"])
    return rows


def parse_pdf(pdf_path: Path, book_id: str | None, grade: int | None, term: int | None):
    doc = pymupdf.open(pdf_path)
    title = ""
    if len(doc):
        for line in doc[0].get_text("text").splitlines():
            if "词语表" in line:
                title = line.strip()
                break
    if grade is None or term is None:
        m = re.search(r"([一二三四五六])年级([上下])册", title)
        if not m:
            raise SystemExit(f"无法从标题识别年级学期：{title!r}，请指定 --grade/--term")
        grade = grade or CN_DIGITS[m.group(1)]
        term = term or (1 if m.group(2) == "上" else 2)
    book_id = book_id or f"cn-{grade}-{term}"
    term_name = "上" if term == 1 else "下"
    name = f"{'一二三四五六'[grade - 1]}年级{term_name}册"

    units: list[dict] = []
    unit_map: dict[int, dict] = {}
    lesson_map: dict[str, dict] = {}
    lessons: list[dict] = []
    words: list[dict] = []
    current_unit = None
    current_lesson = None
    lesson_seq: dict[int, int] = {}
    skipped: list[str] = []

    def ensure_unit(unit_no: int):
        if unit_no not in unit_map:
            unit = {"id": f"u{unit_no}", "name": f"第{unit_no}单元", "lessons": []}
            unit_map[unit_no] = unit
            units.append(unit)
        return unit_map[unit_no]

    for page in doc:
        for row in get_rows(page):
            text = row["text"]
            if not text:
                continue
            # 课文标题行：首 span 为纯数字（单元号），行内其余部分为圈号/序号 + 课文名
            first_span = row["spans"][0]
            first = first_span["text"].strip()
            if first.isdigit() and len(row["spans"]) > 1 and first_span["x"] < 90:
                rest = " ".join(s["text"].strip() for s in row["spans"][1:] if s["text"].strip())
                rest = rest.strip()
                current_unit = int(first)
                unit = ensure_unit(current_unit)
                order = ""
                m_c = CIRCLED_RE.match(rest)
                if m_c:
                    order = m_c.group(0)
                    rest = rest[len(order):].strip()
                else:
                    m_n = re.match(r"^(\d+)\s*(.+)$", rest)
                    if m_n:
                        order = circled_no(int(m_n.group(1)))
                        rest = m_n.group(2).strip()
                title_text = re.sub(r"\s+", "", rest)
                if title_text:
                    lesson_seq[current_unit] = lesson_seq.get(current_unit, 0) + 1
                    lid = f"u{current_unit}-l{lesson_seq[current_unit]}"
                    lesson = {"id": lid, "title": title_text, "order": order, "unit": f"u{current_unit}"}
                    unit["lessons"].append(lesson)
                    lesson_map[lid] = lesson
                    lessons.append(lesson)
                    current_lesson = lid
                    continue
            m_yard = YARD_RE.match(re.sub(r"\s+", "", text))
            if m_yard:
                yard_no = cn_num(m_yard.group(1)) or current_unit or 1
                current_unit = yard_no
                unit = ensure_unit(current_unit)
                lesson_seq[current_unit] = lesson_seq.get(current_unit, 0) + 1
                lid = f"u{current_unit}-l{lesson_seq[current_unit]}"
                lesson = {"id": lid, "title": "语文园地" + m_yard.group(1), "order": "", "unit": f"u{current_unit}"}
                unit["lessons"].append(lesson)
                lesson_map[lid] = lesson
                lessons.append(lesson)
                current_lesson = lid
                continue
            # 只跳过整行标题/班级/姓名等元信息，避免误伤“班级”这类正文词语
            compact = re.sub(r"\s+", "", text)
            if (
                ("词语表" in compact and len(compact) <= 18)
                or re.fullmatch(r"班级[：:]?|姓名[：:]?|班级[：:]?姓名[：:]?", compact)
                or "硬笔书法" in compact
                or re.fullmatch(r"第\d+页共\d+页", compact)
            ):
                skipped.append(compact)
                continue
            if current_lesson is None:
                skipped.append(compact)
                continue
            for span in row["spans"]:
                w = re.sub(r"\s+", "", span["text"])
                if not w or not CJK_RE.search(w):
                    continue
                words.append({
                    "w": w,
                    "supp": span["color"] == 0xFF0000,
                    "unit": f"u{current_unit}",
                    "lesson": current_lesson,
                })

    # 同册同词合并操作键；若任一出现为常规词，则该词整体按常规词处理
    supp_by_word: dict[str, bool] = {}
    for item in words:
        w = item["w"]
        supp_by_word[w] = supp_by_word.get(w, True) and item["supp"]
    seen_by_lesson: set[tuple[str, str]] = set()
    deduped = []
    for item in words:
        w = item["w"]
        pair = (w, item["lesson"])
        if pair in seen_by_lesson:
            continue
        seen_by_lesson.add(pair)
        deduped.append({
            "key": f"{book_id}::{w}",
            "w": w,
            "supp": supp_by_word[w],
            "unit": item["unit"],
            "lesson": item["lesson"],
        })

    if not deduped:
        raise SystemExit("未解析到任何词语")
    if not units:
        raise SystemExit("未解析到任何单元")

    # 确保每个单元末尾都有语文园地条目（教材每单元都有语文园地，但有些 PDF 没列）
    CN_NUM_TO_CN = {1: "一", 2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "七", 8: "八"}
    for unit in units:
        existing_yards = [l for l in unit["lessons"] if l["title"].startswith("语文园地")]
        if existing_yards:
            continue  # PDF 里已有，不用补
        # 在末尾补一个语文园地条目
        unit_no = int(unit["id"][1:])
        yard_cn = CN_NUM_TO_CN.get(unit_no, str(unit_no))
        unit["lessons"].append({
            "id": f"{unit['id']}-yard",
            "title": f"语文园地{yard_cn}",
            "order": "",
            "unit": unit["id"],
        })

    word_count = len({x["w"] for x in deduped})
    supp_count = len({x["w"] for x in deduped if x["supp"]})
    occurrence_keys = [x["key"] for x in deduped]
    dup_words = sorted({x["w"] for x in deduped if occurrence_keys.count(x["key"]) > 1})
    book = {
        "id": book_id,
        "grade": grade,
        "term": term,
        "name": name,
        "title": title or f"{name}词语表",
        "units": units,
        "words": deduped,
    }
    stats = {
        "book": book_id,
        "name": name,
        "pages": len(doc),
        "units": len(units),
        "lessons": len(lessons),
        "word_occurrences": len(deduped),
        "unique_words": word_count,
        "regular_words": word_count - supp_count,
        "supplement_words": supp_count,
        "duplicate_words": dup_words,
        "skipped_lines": skipped,
    }
    return book, stats


def main():
    parser = argparse.ArgumentParser(description="解析语文词语表 PDF")
    parser.add_argument("--pdf", required=True)
    parser.add_argument("--book-id", default=None)
    parser.add_argument("--grade", type=int, default=None)
    parser.add_argument("--term", type=int, choices=[1, 2], default=None)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    pdf_path = Path(args.pdf)
    if not pdf_path.is_absolute():
        pdf_path = ROOT / pdf_path
    book, stats = parse_pdf(pdf_path, args.book_id, args.grade, args.term)
    out = Path(args.out) if args.out else BOOKS_DIR / f"{book['id']}.json"
    if not out.is_absolute():
        out = ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(book, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    print(f"written: {out}")


if __name__ == "__main__":
    main()
