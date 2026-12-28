#!/usr/bin/env python3
"""LINE見張り（Claudeを使わない）。launchd が1分ごとに動かす。

2台で動かす（12/28〜）:
  メイン = 家のMacBook Pro（引数なし）。毎回GASに「動いてるよ」の印（hb_main）を残す。
  控え   = 会社のMac Studio（--backup）。MacBookの印が takeover_sec（既定5分）途切れたときだけ代わりに見張る。
           印が戻ったら何もしなくなる。MacBookは控えが直前まで動いていたら1回だけ見送ってから引き継ぐ。
  「どこまで見たか・どこまで担当に渡したか」（state）はGASに置いて2台で共有する（二重に起こさないため）。
  GASが古い版（印を受け付けない）ならメインは今までどおり手元の state.json だけで動き、控えは何もしない。

LINEのBotが受け取ったメッセージの「トークごとの最新番号」だけを見て、
新着があったトークの担当の定期タスクだけを API で起こす（本文も一緒に渡す）。
新着がなければ何もしない＝クレジットを使わない。

ファイル（このスクリプトと同じフォルダ）:
  config.json … 設定（GASのURL、担当ごとの起こし先URLと鍵、トーク→担当の対応）
  names.json  … ID→名前（/mnt/project-files/line/names.json の写し）
  state.json  … どこまで見たか（自動で作る）
  watch.log   … 記録（1MBを超えたら古い分を捨てる）

使い方:
  python3 line_watch.py            # 1回見る（launchd がこれを呼ぶ）
  python3 line_watch.py --dry      # 起こさずに、起こすはずの中身を表示
  python3 line_watch.py --status   # 今の状態を表示（2台の印が何分前かも）
  python3 line_watch.py --backup   # 控え（Mac Studio）として動く
LINEのメッセージは消さない（--mark は秘書の毎時作業がやる）。
"""
import datetime, json, os, sys, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
P = lambda f: os.path.join(HERE, f)
JST = datetime.timezone(datetime.timedelta(hours=9))
DRY = '--dry' in sys.argv
ROLE = 'backup' if '--backup' in sys.argv else 'main'


def log(msg):
    line = datetime.datetime.now(JST).strftime('%m-%d %H:%M:%S ') + msg
    print(line)
    try:
        if os.path.exists(P('watch.log')) and os.path.getsize(P('watch.log')) > 1_000_000:
            keep = open(P('watch.log'), encoding='utf-8').read()[-200_000:]
            open(P('watch.log'), 'w', encoding='utf-8').write(keep)
        with open(P('watch.log'), 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass


def load(name, default):
    try:
        return json.load(open(P(name), encoding='utf-8'))
    except Exception:
        return default


def save(name, obj):
    tmp = P(name + '.tmp')
    json.dump(obj, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    os.replace(tmp, P(name))


cfg = load('config.json', None)
if not cfg:
    sys.exit('config.json がありません')
names = load('names.json', {})
st = load('state.json', {})
now = time.time()


def gas(extra):
    url = cfg['gas_url'] + extra
    d = json.loads(urllib.request.urlopen(url, timeout=60).read().decode('utf-8'))
    if not d.get('ok'):
        raise RuntimeError('GASの読み出しに失敗（URLか合言葉）')
    return d


def gas_post(obj):
    req = urllib.request.Request(cfg['gas_url'], data=json.dumps(obj, ensure_ascii=False).encode('utf-8'),
                                 method='POST', headers={'Content-Type': 'application/json'})
    d = json.loads(urllib.request.urlopen(req, timeout=60).read().decode('utf-8'))
    if not d.get('ok'):
        raise RuntimeError('GASへの保存に失敗')
    return d


PK = {}                                  # peek の返事（印・共有state）


def peek():
    # メインは毎回「動いてるよ」の印を残す。控えは見るだけ（代わりに動くときは保存のときに印を残す）
    d = gas('&peek=1' + ('&hb=main' if ROLE == 'main' else ''))
    PK.update(d)
    if 'groups' in d:
        return d['groups']
    # GASがまだ古い版のとき: 全件から作る（秘書が処理済みにした分は見えない）
    g = {}
    for r in d.get('rows', []):
        k = r.get('group') or r.get('user') or ''
        g[k] = max(g.get(k, 0), r['seq'])
    return g


def talk_name(k):
    return names.get(k) or ('トーク(' + k[-6:] + ')')


if '--status' in sys.argv:
    try:
        d = gas('&peek=1')
        if 'now' in d:
            for r, label in (('main', 'MacBook（メイン）'), ('backup', 'Mac Studio（控え）')):
                t = (d.get('hb') or {}).get(r)
                print(f"{label}: " + (f"{(d['now'] - t) / 60000:.1f}分前に動いた" if t else 'まだ動いた記録なし'))
            print('共有state: ' + ('あり' if d.get('wstate') else 'まだない'))
            if d.get('wstate'):
                st = json.loads(d['wstate'])
        else:
            print('GASが古い版（印・共有stateなし）')
    except Exception as e:
        print(f'GASに届かない: {e}')
    print(json.dumps(st, ensure_ascii=False, indent=1))
    sys.exit()

try:
    groups = peek()
except Exception as e:
    log(f'GASに届かない: {e}')
    sys.exit(0)

SHARED = 'now' in PK                     # GASが新しい版（印と共有stateあり）
TAKEOVER = cfg.get('takeover_sec', 300) * 1000
hb = PK.get('hb') or {}
flag = P('backup_active')                # 控えが今代わりに動いているかの目印（記録のため）
loaded = ''
if SHARED and PK.get('wstate'):
    loaded = PK['wstate']
    st = json.loads(loaded)

if ROLE == 'backup':
    if not SHARED:
        sys.exit(0)                      # GASが古い版のあいだ、控えは何もしない
    gap = PK['now'] - hb.get('main', 0)
    if gap < TAKEOVER:
        if os.path.exists(flag):
            os.remove(flag)
            log('MacBookの印が戻ったので、控えに戻った')
        sys.exit(0)
    if not loaded:
        sys.exit(0)                      # 共有stateがまだない（メインが一度も新しい版で動いていない）
    if not os.path.exists(flag):
        open(flag, 'w').write(str(now))
        log(f"MacBookの印が{gap / 60000:.0f}分途切れたので、Mac Studioが代わりに見張りを始めた")
elif SHARED:
    if PK['now'] - hb.get('backup', 0) < cfg.get('handback_sec', 75) * 1000:
        log('Mac Studioが直前まで代わりに見ていたので、この回は見送り（次の回から引き継ぐ）')
        sys.exit(0)

seen = st.setdefault('seen', {})        # トークID → ここまで見た番号
fired = st.setdefault('fired', {})      # トークID → ここまで担当に渡した番号
pend = st.setdefault('pending', {})     # トークID → {first, last}（新着に気づいた時刻）

first_run = not st.get('started')
mapping = cfg.get('groups', {})          # トークID → 担当名、または担当名のリスト（複数担当のトーク）
tags = cfg.get('tags', {})               # 担当名 → 本文にこの言葉があればその担当だけ（複数担当のトーク用）


def owners(k):
    w = mapping.get(k)
    return [] if not w else ([w] if isinstance(w, str) else list(w))


for k, n in groups.items():
    if n <= seen.get(k, 0):
        continue
    seen[k] = n
    if first_run:
        fired[k] = n                   # 初回は今ある分を「渡し済み」として始める
        continue
    if not owners(k):
        log(f'新着（担当なし・起こさない）: {talk_name(k)} No.{n}')
        fired[k] = n
        continue
    p = pend.setdefault(k, {'first': now})
    p['last'] = now
    log(f"新着: {talk_name(k)} No.{n} → {'・'.join(owners(k))}")
st['started'] = True

quiet = cfg.get('quiet_sec', 60)        # 続けて届くことが多いので、静かになってから起こす
maxwait = cfg.get('max_wait_sec', 300)  # ただし最初の1通から最大5分で起こす
ready = [k for k, p in pend.items() if now - p['last'] >= quiet or now - p['first'] >= maxwait]
rows_all = []
if ready:
    try:
        rows_all = gas('').get('rows', [])
    except Exception as e:
        log(f'本文の読み出し失敗: {e}')
        ready = []

send = {}                                # 担当 → [(トークID, その回の行, 欠けた範囲)]
for k in ready:
    rows = sorted([r for r in rows_all if (r.get('group') or r.get('user')) == k and r['seq'] > fired.get(k, 0)],
                  key=lambda r: r['seq'])
    who = owners(k)
    if len(who) > 1:
        # 複数担当のトーク: 本文に担当の言葉（例「#よにの」）があればその担当だけ、なければ全員
        # 「#よにの」はどこにあってもよい。#なしの「よにの」は30字以内の短い一言（例「平手さんから よにの」）のときだけ
        def says(r, w):
            t = r.get('text', '')
            return any(('#' + x) in t or (len(t) <= 30 and x in t) for x in tags.get(w, [w]))
        hit = [w for w in who if any(says(r, w) for r in rows)]
        who = hit or who
    gap = '' if rows else f'No.{fired.get(k, 0) + 1}〜{seen[k]}'
    for w in who:
        send.setdefault(w, []).append((k, rows, gap))

for who, items in send.items():
    tgt = cfg.get('targets', {}).get(who) or {}
    keys = [k for k, _, _ in items]
    if not tgt.get('fire_url') or not tgt.get('token'):
        log(f'{who}: 起こし先の設定がない（config.json の targets）→ 見送り')
        continue
    lines = [f'LINE新着（自動の見張りから。{datetime.datetime.now(JST):%m/%d %H:%M}）']
    missing = []
    for k, rows, gap in items:
        if gap:
            missing.append(f'{talk_name(k)} {gap}')
            continue
        lines.append(f'\n【{talk_name(k)}】')
        for r in rows:
            t = datetime.datetime.fromtimestamp(r['ts'] / 1000, JST).strftime('%m/%d %H:%M')
            lines.append(f"{t} {names.get(r.get('user'), '不明(' + r.get('user', '')[-6:] + ')')}  No.{r['seq']}")
            lines.append(r.get('text', ''))
            lines.append('')
    if missing:
        lines.append('※本文はもう秘書が処理済みで取れなかった分: ' + '、'.join(missing)
                     + '。Googleドキュメント「LINE新着まとめ」で原文を見てください。')
    text = '\n'.join(lines)
    if len(text) > 60000:
        text = text[:60000] + '\n…（長すぎるので途中まで。続きは「LINE新着まとめ」）'
    if DRY:
        print(f'===== {who} に渡す中身（--dry なので起こさない） =====\n{text}\n')
        continue
    req = urllib.request.Request(tgt['fire_url'], data=json.dumps({'text': text}).encode('utf-8'), method='POST',
                                 headers={'Authorization': 'Bearer ' + tgt['token'],
                                          'anthropic-version': '2026-10-21',
                                          'Content-Type': 'application/json'})
    try:
        res = json.loads(urllib.request.urlopen(req, timeout=60).read().decode('utf-8'))
        log(f"{who} を起こした（{sum(len(r) for _, r, _ in items)}通） {res.get('claude_code_session_url', '')}")
    except urllib.error.HTTPError as e:
        log(f"{who} を起こせなかった HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}")
        if e.code not in (401, 403, 404):
            for k in keys:
                pend.get(k, {}).setdefault('retry', []).append(who)
    except Exception as e:
        log(f'{who} を起こせなかった: {e}')
        for k in keys:
            pend.get(k, {}).setdefault('retry', []).append(who)

# 起こし終わったトークは片づける（一時的な失敗があったトークは次の回にもう一度。何度失敗しても10回で諦める）
for k in ready:
    p = pend[k]
    if p.get('retry') and p.get('tries', 0) < 10:
        p['tries'] = p.get('tries', 0) + 1
        p.pop('retry')
        continue
    fired[k] = max(fired.get(k, 0), seen[k])
    del pend[k]

# 古いLINEの片づけ（秘書の毎時まとめを止めたあとの代わり。config の ack_after_hours を入れたときだけ、1時間に1回）
ah = cfg.get('ack_after_hours')
if ah and not DRY and now - st.get('last_ack', 0) >= 3600:
    try:
        rs = sorted(gas('').get('rows', []), key=lambda r: r['seq'])
        cut = (now - ah * 3600) * 1000
        n = 0
        for r in rs:
            k = r.get('group') or r.get('user')
            if r['ts'] < cut and k not in pend and r['seq'] <= fired.get(k, 0 if mapping.get(k) else r['seq']):
                n = r['seq']
            else:
                break
        if n:
            gas(f'&ack={n}')
            log(f'片づけ: No.{n} まで消した（{ah}時間より前・渡し済みの分）')
        st['last_ack'] = now
    except Exception as e:
        log(f'片づけ失敗: {e}')

if not DRY:
    save('state.json', st)
    if SHARED:
        body = json.dumps(st, ensure_ascii=False, sort_keys=True)
        if len(body.encode('utf-8')) > 8500:
            log('共有stateが大きすぎてGASに保存できない（9KB上限）→ 手元だけに保存')
        elif ROLE == 'backup' or not loaded or body != json.dumps(json.loads(loaded), ensure_ascii=False, sort_keys=True):
            try:
                gas_post({'op': 'wsave', 'state': body, 'hb': ROLE if ROLE == 'backup' else ''})
            except Exception as e:
                log(f'共有stateの保存失敗: {e}')
