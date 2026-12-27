# -*- coding: utf-8 -*-
"""为词库生成带声调拼音，并在构建阶段缓存词典释义/例句。

- 拼音：pypinyin 短语词库 + 规范词典拼音（优先处理轻声/多音字/儿化）+ data/pinyin_overrides.json（最高优先级）
- 词典：有道 jsonapi（现代汉语规范词典 newhh 为主，ce / 例句兜底）
- 真正存疑的读音（词典与自动读音用字不同、或词典未收录的多音字词）写入 data/pinyin_pending.json
"""
from __future__ import annotations

import argparse
import html
import json
import re
import time
import unicodedata
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from pypinyin import Style, lazy_pinyin, pinyin

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
BOOKS = DATA / "books"
DETAILS_PATH = DATA / "details.json"
OVERRIDES_PATH = DATA / "pinyin_overrides.json"
PENDING_PATH = DATA / "pinyin_pending.json"

API = "https://dict.youdao.com/jsonapi?q="
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) CNWords/1.0"
TAG_RE = re.compile(r"<[^>]+>")
SPACE_RE = re.compile(r"\s+")
PUNCT_RE = re.compile(r"[\s'’\-－–—·•]")


def clean_text(s: str) -> str:
    s = html.unescape(str(s or ""))
    s = TAG_RE.sub("", s)
    return SPACE_RE.sub(" ", s).strip()


def base_letters(text: str) -> str:
    """把带调拼音转为无声调字母串（ü 统一为 v），用于比较与对齐。"""
    t = str(text or "").lower().replace("ɑ", "a").replace("ɡ", "g")
    t = t.replace("ü", "v").replace("u:", "v")
    t = unicodedata.normalize("NFD", t)
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return t


def split_dict_syllables(word: str, dict_py: str, auto_syllables: list[str]) -> list[str] | None:
    """按自动拼音的音节边界切分词典拼音（无声调字母匹配），支持儿化音。"""
    clean = PUNCT_RE.sub("", (dict_py or "").lower()).replace("ɑ", "a").replace("ɡ", "g")
    if not clean:
        return None

    def slice_by(auto_syls: list[str], body: str) -> list[str] | None:
        out = []
        pos = 0
        for syl in auto_syls:
            b = base_letters(syl)
            segment = body[pos:pos + len(b)]
            if len(segment) != len(b) or base_letters(segment) != b:
                return None
            out.append(segment)
            pos += len(b)
        return out if pos == len(body) else None

    # 常规逐音节切分
    res = slice_by(auto_syllables, clean)
    if res is not None:
        return res
    # 儿化：词典把“儿”并入前一音节并在末尾加 r
    if len(auto_syllables) >= 2 and base_letters(auto_syllables[-1]) == "er" and clean.endswith("r"):
        body = clean[:-1]
        res = slice_by(auto_syllables[:-1], body)
        if res is not None:
            res[-1] = res[-1] + "r"
            return res
    return None


def resolve_pinyin(word: str, overrides: dict, book_ids: list[str], dict_py: str | None = None):
    """返回 (最终拼音, 自动拼音, 逐字读音信息, 来源)。"""
    chars = list(word)
    auto_list = lazy_pinyin(word, style=Style.TONE, errors="default")
    auto = " ".join(auto_list)
    dict_list = split_dict_syllables(word, dict_py, auto_list) if dict_py else None
    if dict_list is not None:
        final_list = []
        for i, (ch, auto_syl, d_syl) in enumerate(zip(chars, auto_list, dict_list)):
            # “一/不”保留 pypinyin 的变调结果，其余以规范词典为准（轻声、多音字、儿化）
            if ch in "一不" and base_letters(auto_syl) == base_letters(d_syl):
                final_list.append(auto_syl)
            else:
                final_list.append(d_syl)
        derived = " ".join(final_list)
        src = "dict"
    else:
        derived = auto
        src = "auto"

    chosen = None
    for bid in book_ids:
        k = f"{bid}::{word}"
        if k in overrides:
            chosen = overrides[k]
            break
    if chosen is None and word in overrides:
        chosen = overrides[word]
    final = chosen if chosen else derived
    final_list = final.split()
    char_info = []
    for i, ch in enumerate(chars):
        py = final_list[i] if len(final_list) == len(chars) else (auto_list[i] if i < len(auto_list) else "")
        variants = pinyin(ch, style=Style.TONE, heteronym=True, errors="default")[0]
        uniq = []
        for v in variants:
            if v not in uniq:
                uniq.append(v)
        char_info.append({"c": ch, "py": py, "readings": uniq})
    return final, auto, char_info, ("override" if chosen else src)


def same_reading(auto: str, final: str) -> bool:
    """判断两串拼音用字是否一致（忽略声调与轻声，儿化 er/r 视为一致）。"""
    a = auto.split()
    f = final.split()
    ab = [base_letters(x) for x in a]
    fb = [base_letters(x) for x in f]
    if ab and ab[-1] == "er" and fb and fb[-1] != "er" and fb[-1].endswith("r"):
        return "".join(ab[:-1]) + "r" == "".join(fb)
    return "".join(ab) == "".join(fb)


def fetch_json(word: str, timeout: int = 12) -> dict | None:
    url = API + urllib.parse.quote(word)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    return json.loads(raw.decode("utf-8", errors="replace"))


def parse_dictionary(data: dict) -> dict:
    defs = []
    examples = []
    dict_py = ""

    # 1) 现代汉语规范词典
    newhh = data.get("newhh") or {}
    for item in newhh.get("dataList") or []:
        if not dict_py and item.get("pinyin"):
            dict_py = str(item.get("pinyin") or "")
        for sense in item.get("sense") or []:
            dlist = [clean_text(x) for x in (sense.get("def") or []) if clean_text(x)]
            exlist = [clean_text(x) for x in (sense.get("examples") or []) if clean_text(x)]
            cat = clean_text(sense.get("cat") or "")
            if dlist or exlist:
                defs.append({"cat": cat, "def": dlist, "examples": exlist})
            for ex in exlist:
                if ex not in examples:
                    examples.append(ex)
        break

    # 2) 词典 ce 兜底
    if not defs:
        ce = data.get("ce") or {}
        for w in ce.get("word") or []:
            if not dict_py and w.get("phone"):
                dict_py = str(w.get("phone") or "")
            for trs in w.get("trs") or []:
                for tr in trs.get("tr") or []:
                    l = tr.get("l") or {}
                    tran = clean_text(l.get("#tran") or "")
                    pos = clean_text(l.get("pos") or "")
                    if tran:
                        defs.append({"cat": pos, "def": [tran], "examples": []})

    # 3) 例句兜底
    if len(examples) < 2:
        sents = (data.get("blng_sents_part") or {}).get("sentence-pair") or []
        for pair in sents:
            s = clean_text(pair.get("sentence") or "")
            if s and s not in examples:
                examples.append(s)
            if len(examples) >= 2:
                break

    return {"defs": defs, "examples": examples, "dictPinyin": dict_py}


def build_entry(word: str, overrides: dict, book_ids: list[str], old: dict | None, parsed: dict | None):
    dict_py = (parsed or {}).get("dictPinyin") or (old or {}).get("dictPinyin") or ""
    final, auto, chars, src = resolve_pinyin(word, overrides, book_ids, dict_py)
    entry = {
        "py": final,
        "chars": chars,
    }
    if parsed and (parsed["defs"] or parsed["examples"]):
        entry["defs"] = parsed["defs"]
        entry["examples"] = parsed["examples"][:4]
        entry["source"] = "有道词典 · 现代汉语规范词典" if parsed["defs"] else "有道词典"
    elif old:
        entry["defs"] = old.get("defs", [])
        entry["examples"] = old.get("examples", [])[:4]
        entry["source"] = old.get("source", "")
    else:
        entry["defs"] = []
        entry["examples"] = []
        entry["source"] = ""
    if dict_py:
        entry["dictPinyin"] = dict_py
    # 用于生成存疑清单
    meta = {"auto": auto, "src": src, "chars": chars, "has_dict_py": bool(dict_py)}
    return entry, meta


def fetch_worker(word: str):
    data = None
    last_err = None
    for attempt in range(4):
        try:
            data = fetch_json(word)
            if isinstance(data, dict):
                break
        except Exception as e:  # noqa: BLE001
            last_err = str(e)
            time.sleep(0.6 * (attempt + 1))
    if not isinstance(data, dict):
        return word, None, last_err
    return word, parse_dictionary(data), None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--refresh", action="store_true", help="忽略已有缓存重新抓取")
    parser.add_argument("--no-network", action="store_true", help="只重新计算拼音和存疑清单")
    args = parser.parse_args()

    details: dict = {}
    if DETAILS_PATH.exists() and not args.refresh:
        try:
            details = json.loads(DETAILS_PATH.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            details = {}
    overrides: dict = {}
    if OVERRIDES_PATH.exists():
        try:
            overrides = json.loads(OVERRIDES_PATH.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            overrides = {}
    if not OVERRIDES_PATH.exists():
        OVERRIDES_PATH.write_text("{}\n", encoding="utf-8")

    word_books: dict[str, list[str]] = {}
    for path in sorted(BOOKS.glob("*.json")):
        book = json.loads(path.read_text(encoding="utf-8"))
        for item in book.get("words", []):
            lst = word_books.setdefault(item["w"], [])
            if book["id"] not in lst:
                lst.append(book["id"])

    all_words = sorted(word_books)
    need_fetch = [w for w in all_words if args.refresh or w not in details or (not details[w].get("dictPinyin") and not details[w].get("defs"))]
    if args.no_network:
        need_fetch = []
    print(f"unique words: {len(all_words)}, need fetch: {len(need_fetch)}", flush=True)

    failed = []
    fetched = 0
    if need_fetch:
        t0 = time.time()
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futs = {pool.submit(fetch_worker, w): w for w in need_fetch}
            for fut in as_completed(futs):
                word, parsed, err = fut.result()
                if parsed is None:
                    failed.append((word, err))
                else:
                    old = details.get(word)
                    entry, _ = build_entry(word, overrides, word_books[word], old, parsed)
                    details[word] = entry
                fetched += 1
                if fetched % 40 == 0 or fetched == len(need_fetch):
                    print(f"fetched {fetched}/{len(need_fetch)} ({time.time() - t0:.1f}s), failed={len(failed)}", flush=True)
                if fetched % 40 == 0:
                    DETAILS_PATH.write_text(json.dumps(details, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")

    pending = []
    for w in all_words:
        old = details.get(w)
        entry, meta = build_entry(w, overrides, word_books[w], old, None)
        details[w] = entry
        reasons = []
        if meta["src"] == "override":
            continue
        dict_py = entry.get("dictPinyin", "")
        if dict_py:
            if not same_reading(meta["auto"], entry["py"]):
                reasons.append("规范词典读音与自动读音不同")
        elif any(len(c["readings"]) > 1 for c in meta["chars"]):
            reasons.append("含多音字且词典未返回拼音")
        if reasons:
            pending.append({
                "word": w,
                "auto": meta["auto"],
                "current": entry["py"],
                "dict": dict_py,
                "readings": [f"{c['c']}:{'/'.join(c['readings'])}" for c in meta["chars"] if len(c["readings"]) > 1],
                "books": word_books[w],
                "reason": "；".join(reasons),
            })

    DETAILS_PATH.write_text(json.dumps(details, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    PENDING_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2), encoding="utf-8")
    ok = sum(1 for w in all_words if details[w].get("defs") or details[w].get("examples"))
    print(json.dumps({
        "words": len(all_words),
        "with_details": ok,
        "without_details": len(all_words) - ok,
        "pending_pinyin": len(pending),
        "failed_fetch": len(failed),
        "sample_failed": failed[:5],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
