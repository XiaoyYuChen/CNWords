# -*- coding: utf-8 -*-
"""构建：读取 data/ 数据并注入 template.html，生成可直接打开的 index.html。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from pypinyin import Style, lazy_pinyin

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
BOOKS_DIR = DATA / "books"
DETAILS_PATH = DATA / "details.json"
OVERRIDES_PATH = DATA / "pinyin_overrides.json"
CATALOG_PATH = DATA / "catalog.json"
TEMPLATE_PATH = ROOT / "template.html"
OUT_PATH = ROOT / "index.html"

CN_NUM = "一二三四五六"
PLACEHOLDER = "/*__CN_DATA__*/"
AUDIO_PLACEHOLDER = "/*__CN_AUDIO__*/"
AUDIO_DIR = DATA / "audio"


def build_catalog(available: set[str]) -> list[dict]:
    catalog = []
    for grade in range(1, 7):
        for term in (1, 2):
            bid = f"cn-{grade}-{term}"
            catalog.append({
                "id": bid,
                "grade": grade,
                "term": term,
                "name": f"{CN_NUM[grade - 1]}年级{'上' if term == 1 else '下'}册",
                "available": bid in available,
            })
    return catalog


def fail(errors: list[str]):
    print("数据校验失败：", file=sys.stderr)
    for e in errors:
        print("  - " + e, file=sys.stderr)
    raise SystemExit(1)


def main():
    if not TEMPLATE_PATH.exists():
        fail(["缺少 template.html"])
    try:
        details = json.loads(DETAILS_PATH.read_text(encoding="utf-8")) if DETAILS_PATH.exists() else {}
    except Exception as e:  # noqa: BLE001
        fail([f"details.json 解析失败：{e}"])
    try:
        overrides = json.loads(OVERRIDES_PATH.read_text(encoding="utf-8")) if OVERRIDES_PATH.exists() else {}
    except Exception as e:  # noqa: BLE001
        fail([f"pinyin_overrides.json 解析失败：{e}"])

    book_files = sorted(BOOKS_DIR.glob("*.json"))
    available = {p.stem for p in book_files}
    catalog = build_catalog(available)
    CATALOG_PATH.write_text(json.dumps(catalog, ensure_ascii=False, indent=1), encoding="utf-8")

    errors: list[str] = []
    books: dict[str, dict] = {}
    for path in book_files:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            errors.append(f"{path.name} 解析失败：{e}")
            continue
        bid = raw.get("id")
        if not bid or bid != path.stem:
            errors.append(f"{path.name}: id 与文件名不一致")
            continue
        units = raw.get("units") or []
        lesson_ids = {l["id"] for u in units for l in u.get("lessons", [])}
        unit_ids = {u["id"] for u in units}
        if not units:
            errors.append(f"{bid}: 没有单元")
        words = []
        seen_keys = set()
        for idx, item in enumerate(raw.get("words") or []):
            w = str(item.get("w") or "").strip()
            key = str(item.get("key") or f"{bid}::{w}")
            if not w:
                errors.append(f"{bid}: 第 {idx + 1} 个词缺少词面")
                continue
            if not key.startswith(bid + "::"):
                errors.append(f"{bid}: 词条 key 非法 {key}")
            if item.get("lesson") not in lesson_ids:
                errors.append(f"{bid}: 「{w}」所属课文 {item.get('lesson')} 不存在")
            if item.get("unit") not in unit_ids:
                errors.append(f"{bid}: 「{w}」所属单元 {item.get('unit')} 不存在")
            if not isinstance(item.get("supp"), bool):
                errors.append(f"{bid}: 「{w}」supp 不是布尔值")
            py = (
                overrides.get(f"{bid}::{w}")
                or overrides.get(w)
                or (details.get(w) or {}).get("py")
                or " ".join(lazy_pinyin(w, style=Style.TONE, errors="default"))
            )
            if not str(py).strip():
                errors.append(f"{bid}: 「{w}」缺少拼音")
            if key in seen_keys and (
                item.get("unit") != next(x["unit"] for x in words if x["key"] == key)
            ):
                pass  # 同词跨课重复是允许的
            seen_keys.add(key)
            words.append({
                "key": key,
                "w": w,
                "py": str(py).strip(),
                "supp": bool(item.get("supp")),
                "unit": item.get("unit"),
                "lesson": item.get("lesson"),
            })
        if not words:
            errors.append(f"{bid}: 没有词语")
        books[bid] = {
            "id": bid,
            "grade": raw.get("grade"),
            "term": raw.get("term"),
            "name": raw.get("name") or bid,
            "units": units,
            "words": words,
        }

    if not books:
        errors.append("data/books/ 下没有可用词库")
    if len(catalog) != 12 or not all(c.get("available") is not None for c in catalog):
        errors.append("catalog 应为 12 册")
    if errors:
        fail(errors)

    public_details = {}
    for w, entry in details.items():
        if not isinstance(entry, dict):
            continue
        public_details[w] = {
            "py": entry.get("py", ""),
            "chars": entry.get("chars", []),
            "defs": entry.get("defs", []),
            "examples": entry.get("examples", []),
            "source": entry.get("source", ""),
        }

    payload = {
        "catalog": catalog,
        "books": books,
        "details": public_details,
    }
    data_js = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")

    # 扫描预合成音频
    prebuilt: dict[str, dict[str, str]] = {}
    if AUDIO_DIR.exists():
        for book_manifest in AUDIO_DIR.glob("*/manifest.json"):
            try:
                m = json.loads(book_manifest.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            bid = m.get("book_id") or book_manifest.parent.name
            words_map = m.get("words") or {}
            # manifest 里存的是 {word: filename}，前端需要 {word: 路径}
            prebuilt[bid] = {
                w: f"data/audio/{bid}/{fn}" for w, fn in words_map.items()
            }
    audio_js = json.dumps(prebuilt, ensure_ascii=False, separators=(",", ":"))

    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    if PLACEHOLDER not in template:
        fail([f"template.html 缺少注入占位符 {PLACEHOLDER}"])
    html = template.replace(PLACEHOLDER, data_js).replace(AUDIO_PLACEHOLDER, audio_js)
    OUT_PATH.write_text(html, encoding="utf-8")

    total_words = sum(len({x["key"] for x in b["words"]}) for b in books.values())
    prebuilt_count = sum(len(v) for v in prebuilt.values())
    print(f"built: {OUT_PATH}")
    print(f"books: {len(books)} ({', '.join(sorted(books))}), unique words: {total_words}, details: {len(public_details)}")
    print(f"prebuilt audio: {len(prebuilt)} books, {prebuilt_count} words total")
    print(f"index.html size: {OUT_PATH.stat().st_size / 1024:.1f} KB")


if __name__ == "__main__":
    main()
