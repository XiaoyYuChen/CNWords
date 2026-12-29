#!/usr/bin/env python3
"""
火山引擎豆包语音 V3 HTTP Chunked 批量合成
- 新版控制台鉴权：X-Api-Key + X-Api-Resource-Id
- 支持豆包语音合成模型 2.0 音色（uranus_bigtts 后缀，如 Tina老师 2.0）
- 返回 JSON 事件流，拼接所有 audio.data 即为完整 mp3
"""
import argparse
import base64
import json
import sys
import time
import uuid
import urllib.request
import urllib.error
from pathlib import Path

ROOT = Path(__file__).parent.resolve()
ENV_FILE = ROOT / ".env"
BOOKS_DIR = ROOT / "data" / "books"
AUDIO_DIR = ROOT / "data" / "audio"
API_URL = "https://openspeech.bytedance.com/api/v3/tts/unidirectional"


def load_env():
    env = {}
    if not ENV_FILE.exists():
        print(f"ERROR: .env not found at {ENV_FILE}")
        sys.exit(1)
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()
    return env


def synthesize_one(api_key: str, voice: str, speech_rate: int,
                   loudness_rate: int, text: str) -> bytes | None:
    headers = {
        "X-Api-Key": api_key,
        "X-Api-Resource-Id": "seed-tts-2.0",
        "X-Api-Request-Id": str(uuid.uuid4()),
        "Content-Type": "application/json",
    }
    payload = {
        "user": {"uid": "local-synth"},
        "namespace": "TextToSpeech",
        "req_params": {
            "text": text,
            "speaker": voice,
            "audio_params": {
                "format": "mp3",
                "sample_rate": 24000,
                "speech_rate": speech_rate,
                "loudness_rate": loudness_rate,
            },
        },
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    for attempt in range(3):
        try:
            req = urllib.request.Request(API_URL, data=body, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read()

            # V3 HTTP Chunked: 每行一个 JSON 对象
            # 前几行 code=0, data=base64 mp3 chunk；最后一行 code=20000000 OK 结束
            all_audio = bytearray()
            for line in raw.split(b"\n"):
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                data = ev.get("data")
                if data and isinstance(data, str):
                    all_audio.extend(base64.b64decode(data))

            if len(all_audio) > 100:
                return bytes(all_audio)
            print(f"  no audio data extracted ({len(raw)} bytes raw)")
            return None
        except urllib.error.HTTPError as e:
            body_text = e.read().decode("utf-8", errors="replace")[:400]
            print(f"  HTTP {e.code}: {body_text}")
            return None
        except Exception as e:
            print(f"  attempt {attempt+1} exception: {e}")
            time.sleep(2)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True, help="book id, e.g. cn-3-1")
    ap.add_argument("--only", nargs="+", help="only synthesize these words")
    ap.add_argument("--force", action="store_true", help="overwrite existing mp3")
    ap.add_argument("--rate-limit", type=float, default=0.5, help="interval between requests (s)")
    args = ap.parse_args()

    env = load_env()
    api_key = env.get("VOLC_API_KEY", "")
    voice = env.get("VOLC_TTS_VOICE", "zh_female_yingyujiaoxue_uranus_bigtts")
    speech_rate = int(env.get("VOLC_TTS_SPEECH_RATE", "-17"))
    loudness_rate = int(env.get("VOLC_TTS_LOUDNESS_RATE", "0"))

    print(f"API Key: {api_key[:8]}...{api_key[-4:] if len(api_key) > 12 else ''}")
    print(f"Voice:         {voice}")
    print(f"Resource-Id:   seed-tts-2.0")
    print(f"Speech rate:   {speech_rate}  Loudness: {loudness_rate}")

    if not api_key:
        print("ERROR: VOLC_API_KEY not set in .env")
        sys.exit(1)

    book_file = BOOKS_DIR / f"{args.book}.json"
    if not book_file.exists():
        print(f"ERROR: book file not found: {book_file}")
        sys.exit(1)
    book = json.loads(book_file.read_text(encoding="utf-8"))
    all_words = sorted({w["w"] for w in book["words"]})
    print(f"Book {args.book}: {len(all_words)} unique words")

    words = list(args.only) if args.only else all_words
    out_dir = AUDIO_DIR / args.book
    out_dir.mkdir(parents=True, exist_ok=True)

    ok, fail, skip = 0, 0, 0
    failed_words = []
    manifest = {}

    for i, w in enumerate(words, 1):
        safe = w.replace("/", "_").replace("\\", "_").replace(":", "_")
        mp3_path = out_dir / f"{safe}.mp3"
        manifest[w] = f"{safe}.mp3"

        if mp3_path.exists() and not args.force:
            skip += 1
            if i <= 5 or i % 25 == 0:
                print(f"[{i}/{len(words)}] SKIP {w}")
            continue

        print(f"[{i}/{len(words)}] SYNC {w} ... ", end="", flush=True)
        data = synthesize_one(api_key, voice, speech_rate, loudness_rate, w)
        if data and len(data) > 100:
            mp3_path.write_bytes(data)
            ok += 1
            print(f"OK ({len(data)} bytes)")
        else:
            fail += 1
            failed_words.append(w)
            print("FAIL")

        time.sleep(args.rate_limit)

    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps({
        "book_id": args.book,
        "voice_type": voice,
        "resource_id": "seed-tts-2.0",
        "speech_rate": speech_rate,
        "loudness_rate": loudness_rate,
        "encoding": "mp3",
        "count": ok + skip,
        "failed": failed_words,
        "words": manifest,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\nDone. ok={ok}  skip={skip}  fail={fail}")
    if failed_words:
        print(f"Failed words: {failed_words}")
    print(f"Manifest: {manifest_path}")


if __name__ == "__main__":
    main()
