#!/bin/bash
# Mac Studio を LINE見張りの「控え」にする（12/28）。
# 使い方（Mac Studioのターミナルに1行貼る）:
#   curl -fsSL https://raw.githubusercontent.com/mabusiize-coder/apps/<コミット>/tools/line_watch/install_studio.sh | bash -s <コミット>
# 前もって、MacBookの ~/line_watch/config.json・names.json・line_watch.py の3つを
#   iCloud Drive の「line_watch_移し」フォルダ か Mac Studio の「ダウンロード」に置いておく（このスクリプトが ~/line_watch へ移す）。
set -e
REV="${1:?コミットを付けてください}"
SRC="https://raw.githubusercontent.com/mabusiize-coder/apps/$REV/tools/line_watch"
D="$HOME/line_watch"
ICL="$HOME/Library/Mobile Documents/com~apple~CloudDocs/line_watch_移し"
mkdir -p "$D"

# 1. 設定（鍵入り）を移す。iCloud・ダウンロードに残さない
for f in config.json names.json; do
  if [ -f "$ICL/$f" ]; then mv -f "$ICL/$f" "$D/$f"
  elif [ -f "$HOME/Downloads/$f" ]; then mv -f "$HOME/Downloads/$f" "$D/$f"
  fi
  [ -f "$D/$f" ] || { echo "✗ $f が見つかりません（iCloud Driveの line_watch_移し か ダウンロード に置いてください）"; exit 1; }
done

# 2. 見張りの本体（MacBookと同じものを使う。iCloudに置いてあればそれ、なければこのリポジトリの版）
if [ -f "$ICL/line_watch.py" ]; then mv -f "$ICL/line_watch.py" "$D/line_watch.py"
elif [ -f "$HOME/Downloads/line_watch.py" ]; then mv -f "$HOME/Downloads/line_watch.py" "$D/line_watch.py"
else curl -fsSL "$SRC/line_watch.py" -o "$D/line_watch.py.new" && mv -f "$D/line_watch.py.new" "$D/line_watch.py"
fi
grep -q -- "--backup" "$D/line_watch.py" || { echo "✗ line_watch.py が2台用の版ではありません。秘書に伝えてください"; exit 1; }

rmdir "$ICL" 2>/dev/null || true

# 3. python3（入っていないときにインストール画面を出さないよう、先に確かめる）
PY=""
if xcode-select -p >/dev/null 2>&1 && [ -x /usr/bin/python3 ]; then PY=/usr/bin/python3; fi
for c in /opt/homebrew/bin/python3 /usr/local/bin/python3; do [ -z "$PY" ] && [ -x "$c" ] && PY="$c"; done
[ -n "$PY" ] || { echo "✗ python3 が見つかりません。秘書に伝えてください"; exit 1; }

# 4. 1分ごとに「控え」として動かす（MacBookの印が5分途切れたときだけ代わりに見張る）
PL="$HOME/Library/LaunchAgents/jp.inoue.linewatch.backup.plist"
mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PL" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>jp.inoue.linewatch.backup</string>
  <key>ProgramArguments</key>
  <array><string>$PY</string><string>-I</string><string>$D/line_watch.py</string><string>--backup</string></array>
  <key>WorkingDirectory</key><string>$D</string>
  <key>StartInterval</key><integer>60</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>/dev/null</string>
  <key>StandardErrorPath</key><string>$D/error.log</string>
</dict>
</plist>
PLIST
launchctl bootout "gui/$(id -u)/jp.inoue.linewatch.backup" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PL"

echo "✓ Mac Studio の控えを入れました。今の状態:"
"$PY" -I "$D/line_watch.py" --status | head -3
echo "（止めるとき: launchctl bootout gui/\$(id -u)/jp.inoue.linewatch.backup）"
