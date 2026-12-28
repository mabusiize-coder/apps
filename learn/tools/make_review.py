#!/usr/bin/env python3
"""総復習の回：復習のJSON → 音声(MP3)と一覧の更新

使い方:  python3 learn/tools/make_review.py review.json
  review.json : {"r": 1, "range": [1, 10], "title", "kicker", "lead", "sections": [...], "keys", "practice"}
                sections の各項目は book（design / video / both）と、講のまとめなら n・title を持つ
書き出すもの:
  learn/reviews/NN.json, NN.mp3, index.json（ページの「復習」タブが読む）
毎朝の講義（lessons/）には触れない。Gemini の枠を節約するため、同じ声の章は 700 字までまとめて読ませる。
注意: gemini-3.8-flash-tts は本文にない文を足して読むことがあった（2026-12-07）。作ったら書き起こしで確かめる。
"""
import json, os, re, subprocess, sys, wave
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_lesson as ml
ml.CHUNK = int(os.environ.get("REVIEW_CHUNK", ml.CHUNK))

ROOT = ml.ROOT
OUT = os.path.join(ROOT, "reviews")
PACK = int(os.environ.get("REVIEW_PACK", 700))
ml.MODELS[:] = [m for m in os.environ.get("GEMINI_TTS_MODELS",
                "gemini-3.1-flash-tts-preview,gemini-3.8-flash-tts,gemini-2.5-flash-preview-tts").split(",") if m]
_gemini = ml.gemini
DEAD = set()


def gemini(text, voice):
    """1日の枠を使い切ったモデルは、待たずに外して次へ"""
    while True:
        live = [m for m in ml.MODELS if m not in DEAD]
        if not live: raise RuntimeError("Gemini TTS の今日の枠がありません")
        keep = ml.MODELS[:]
        ml.MODELS[:] = live[:1]
        try:
            return _gemini(text, voice)
        except RuntimeError as e:
            print(f"  {live[0]} を外します: {str(e)[:160]}", file=sys.stderr)
            DEAD.add(live[0])
        finally:
            ml.MODELS[:] = keep


ml.gemini = gemini


def script(d):
    cur = ml.CUR
    lo, hi = d["range"]
    if d.get("book"):
        return whole_book(d)
    ch = [{"title": "はじめに", "voice": "design",
           "text": f"毎日の講義、総復習。第{lo}回から第{hi}回まで。" + ml.raw(d["lead"])}]
    seen = set()
    for s in d["sections"]:
        b = s["book"]
        head = ""
        if b in cur["books"]:
            if b not in seen:
                head = f"ここからは、{cur['books'][b]['name']}のおさらいです。"; seen.add(b)
            head += f"{cur['books'][b]['name']}、第{s['n']}講。{ml.raw(s['title'])}。"
        else:
            head = ml.raw(s["h"]) + "。"
        ch.append({"title": ml.raw(s["h"]), "voice": b if b in cur["books"] else "design", "text": head + ml.raw(s["body"])})
    nums = ["一つ目", "二つ目", "三つ目", "四つ目", "五つ目", "六つ目"]
    ch.append({"title": "今日の要点", "voice": "design", "text": "今日の要点です。" + "".join(
        f"{nums[i] if i < 6 else ''}、{ml.raw(k).rstrip('。')}。" for i, k in enumerate(d["keys"]))})
    p = d["practice"]
    nxt = next((x for x in cur["lessons"] if x["no"] == hi + 1), None)
    t = "最後に、今日の課題です。" + ml.raw(p["title"]) + "。" + ml.raw(p["body"]) + "以上、総復習でした。"
    if nxt: t += f"次は、{cur['books'][nxt['book']]['name']}、第{nxt['n']}講、{nxt['title']}です。"
    ch.append({"title": "今日の課題", "voice": "design", "text": t})
    return ch


def whole_book(d):
    """1冊を通しで聴く回（book を持つ復習）。声はその本の声だけ。部の頭では部の名前を読む"""
    cur, b = ml.CUR, d["book"]
    name = cur["books"][b]["name"]
    ch = [{"title": "はじめに", "voice": b, "text": f"毎日の講義、{name}を通しで。" + ml.raw(d["lead"])}]
    for s in d["sections"]:
        body = ml.raw(s["body"])
        head = f"第{s['n']}講。{ml.raw(s['title'])}。"
        if s.get("part_intro"):
            head = ml.raw(s["part_intro"]) + head
        ch.append({"title": f"第{s['n']}講 {ml.raw(s['h'])}", "voice": b, "text": head + body})
    nums = ["一つ目", "二つ目", "三つ目", "四つ目", "五つ目", "六つ目", "七つ目"]
    ch.append({"title": "この本の要点", "voice": b, "text": "最後に、この本の要点です。" + "".join(
        f"{nums[i] if i < 7 else ''}、{ml.raw(k).rstrip('。')}。" for i, k in enumerate(d["keys"]))})
    p = d["practice"]
    ch.append({"title": "課題", "voice": b, "text": "課題です。" + ml.raw(p["title"]) + "。" + ml.raw(p["body"]) +
               f"以上、{name}を通しで聴く回でした。気になった講は、ページの目次から、その講だけ聞き直せます。"})
    return ch


def main(path):
    d = json.load(open(path, encoding="utf-8"))
    r = d["r"]
    ch = script(d)
    for c in ch: c["text"] = ml.speakable(c["text"])
    # 同じ声で続く章を PACK 字までまとめる
    groups = []
    for c in ch:
        g = groups[-1] if groups else None
        if g and g["voice"] == c["voice"] and sum(len(x["text"]) for x in g["ch"]) + len(c["text"]) <= PACK:
            g["ch"].append(c)
        else:
            groups.append({"voice": c["voice"], "ch": [c]})
    print(f"{len(ch)}章 → Gemini {len(groups)}回（目安）", file=sys.stderr)
    pcm, pos = [], 0.0
    for g in groups:
        text = "".join(c["text"] for c in g["ch"])
        x = ml.say(text, ml.VOICE[g["voice"]])
        # まとめた章の頭の時刻は字数の比で割り振る
        tot, acc = len(text), 0
        for c in g["ch"]:
            c["t"] = round(pos + len(x) / 24000 * acc / tot, 2); acc += len(c["text"])
        pcm += [x, np.zeros(int(24000 * 0.8), np.float32)]
        pos += (len(x) + int(24000 * 0.8)) / 24000
        print(f"  {' / '.join(c['title'] for c in g['ch'])} → {pos/60:.1f}分", file=sys.stderr)
    a = np.concatenate(pcm)
    a = np.clip(a / max(1.0, np.abs(a).max()) * 30000, -32768, 32767).astype(np.int16)
    os.makedirs(OUT, exist_ok=True)
    wav = os.path.join(OUT, f"{r:02d}.wav")
    with wave.open(wav, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(a.tobytes())
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", wav, "-ac", "1", "-c:a", "libmp3lame",
                    "-b:a", "48k", os.path.join(OUT, f"{r:02d}.mp3")], check=True)
    os.remove(wav)
    d["audio"] = {"src": f"{r:02d}.mp3", "dur": round(pos, 1), "engine": "gemini",
                  "chapters": [{"t": c["t"], "title": c["title"]} for c in ch]}
    json.dump(d, open(os.path.join(OUT, f"{r:02d}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    ip = os.path.join(OUT, "index.json")
    idx = json.load(open(ip, encoding="utf-8")) if os.path.exists(ip) else []
    idx = [x for x in idx if x["r"] != r] + [{"r": r, "range": d["range"], "title": d["title"],
                                             "date": d.get("date", ""), "dur": round(pos), **({"book": d["book"]} if d.get("book") else {})}]
    json.dump(sorted(idx, key=lambda x: x["r"]), open(ip, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"ok 総復習{r}（第{d['range'][0]}〜{d['range'][1]}回） {pos/60:.1f}分")


if __name__ == "__main__":
    main(sys.argv[1])
