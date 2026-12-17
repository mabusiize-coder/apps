#!/usr/bin/env python3
"""音声なしで講義を公開する（文字と図だけ）

使い方:  python3 learn/tools/publish_text.py lesson.json [lesson2.json ...]
  make_lesson.py と同じ講義のJSON（書き方は learn/tools/LESSON.md）を受け取り、
  learn/lessons/NNN.json と index.json を書く。音声（audio）は付けない。
  あとで声を付けたくなったら、同じJSONを make_lesson.py に渡せばそのまま上書きされる。
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_lesson import LES, check, CUR


def main(paths):
    ip = os.path.join(LES, "index.json")
    idx = json.load(open(ip, encoding="utf-8")) if os.path.exists(ip) else []
    for path in paths:
        d = check(json.load(open(path, encoding="utf-8")))
        d.pop("audio", None)
        no = d["no"]
        chars = len(d["lead"]) + sum(len(s["body"]) for s in d["sections"])
        json.dump(d, open(os.path.join(LES, f"{no:03d}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        idx = [x for x in idx if x["no"] != no] + [{"no": no, "book": d["book"], "n": d["n"], "title": d["title"],
                                                   "date": d.get("date", ""), "read": max(5, round(chars / 500))}]
        print(f"ok 第{no}回（{CUR['books'][d['book']]['name']} 第{d['n']}講）{chars}字 図{sum(1 for s in d['sections'] if s.get('fig'))}")
    json.dump(sorted(idx, key=lambda x: x["no"]), open(ip, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main(sys.argv[1:])
