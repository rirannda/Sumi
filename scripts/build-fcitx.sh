#!/usr/bin/env bash
# Build against the Qt SDK matching PySide6's private platform input ABI.
set -eu
qt_sdk=${1:?Pass the matching Qt SDK prefix}
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
git -C "$stage" init -q
git -C "$stage" fetch -q --depth 1 https://github.com/fcitx/fcitx5-qt.git bb7dfb0c0bea189d1ebd2d4dab1a1dfbdaed347a
git -C "$stage" checkout -q --detach FETCH_HEAD
cmake -S "$stage" -B "$stage/build" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_BUILD_WITH_INSTALL_RPATH=ON \
    '-DCMAKE_INSTALL_RPATH=$ORIGIN/../../lib' -DCMAKE_PREFIX_PATH="$qt_sdk" -DBUILD_ONLY_PLUGIN=ON -DENABLE_QT5=OFF \
    -DENABLE_QT6_WAYLAND_WORKAROUND=OFF
cmake --build "$stage/build" --target fcitx5platforminputcontextplugin-qt6 --parallel 2
python - "$stage" <<'PY'
from pathlib import Path
import shutil
import sys
import PySide6
from PySide6.QtCore import QCoreApplication, QPluginLoader
app = QCoreApplication([])
plugins = Path(PySide6.__file__).parent / "Qt/plugins"
source = next(Path(sys.argv[1]).glob("build/**/libfcitx5platforminputcontextplugin.so"))
plugin = shutil.copy2(source, plugins / "platforminputcontexts")
loader = QPluginLoader(str(plugin))
if not loader.load():
    sys.exit(loader.errorString())
PY
if [[ -n "${RUNNER_TEMP:-}" ]]; then
    notices="$RUNNER_TEMP/sumi-fcitx-notices"
    mkdir -p "$notices"
    cp "$stage"/LICENSES/*.txt "$notices/"
    grep -rhE 'SPDX-FileCopyrightText:|Copyright \(C\)' "$stage/qt6/platforminputcontext" "$stage/qt6/dbusaddons" "$stage/common" | sort -u > "$notices/AUTHORS"
fi
