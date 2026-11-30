#!/usr/bin/env bash
# Run under xvfb-run and dbus-run-session with a private input-method profile.
set -eu
stage=$(mktemp -d)
export XDG_CONFIG_HOME="$stage/config" XDG_DATA_HOME="$stage/data" XDG_CACHE_HOME="$stage/cache"
export QT_QPA_PLATFORM=xcb QT_IM_MODULE=fcitx XMODIFIERS=@im=fcitx
mkdir -p "$XDG_CONFIG_HOME/fcitx5"
cat > "$XDG_CONFIG_HOME/fcitx5/profile" <<'PROFILE'
[Groups/0]
Name=Default
Default Layout=us
DefaultIM=mozc

[Groups/0/Items/0]
Name=keyboard-us

[Groups/0/Items/1]
Name=mozc

[GroupOrder]
0=Default
PROFILE
fcitx5 &
ime_pid=$!
touch "$stage/ime-test.typ"
dist/Sumi/Sumi "$stage/ime-test.typ" &
app_pid=$!
cleanup() {
    kill "$app_pid" "$ime_pid" 2>/dev/null || true
    wait "$app_pid" || true
    wait "$ime_pid" || true
    rm -rf "$stage"
}
trap cleanup EXIT
window=$(timeout 30 xdotool search --sync --onlyvisible --name '^ime-test.typ')
xdotool windowfocus --sync "$window" mousemove --window "$window" 450 220 click 1
for attempt in {1..30}; do
    fcitx5-remote -s mozc || true
    if [[ "$(fcitx5-remote -n)" == mozc ]]; then break; fi
    sleep 0.3
done
test "$(fcitx5-remote -n)" = mozc
xdotool type --delay 150 'nihonn'
xdotool key Return
sleep 0.4
xdotool key ctrl+s
for attempt in {1..40}; do
    if grep -q 'にほん' "$stage/ime-test.typ"; then exit 0; fi
    sleep 0.25
done
cat "$stage/ime-test.typ"
exit 1
