# PyInstaller builds a directory bundle on each target operating system.
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, copy_metadata, get_package_paths

# The Wasmtime wheel loads a private library via ctypes. Its leading
# underscore does not match PyInstaller's usual shared-library patterns.
wasmtime_dir = Path(get_package_paths("wasmtime")[1])
runtime = [(str(lib), str(Path("wasmtime") / lib.parent.name))
           for lib in wasmtime_dir.glob("*/*wasmtime.*") if lib.is_file()]
assert len(runtime) == 1, "Wasmtime native library missing"
qt_dir = Path(get_package_paths("PySide6")[1]) / "Qt"
input_plugin = qt_dir / "plugins/platforminputcontexts/libfcitx5platforminputcontextplugin.so"
if input_plugin.is_file():
    runtime.append((str(input_plugin), "PySide6/Qt/plugins/platforminputcontexts"))
a = Analysis(["sumi/__main__.py"], pathex=["."], binaries=runtime,
             datas=collect_data_files("sumi") + collect_data_files("certifi") + copy_metadata("pypdfium2") + copy_metadata("fast-diff-match-patch"),
             hiddenimports=["certifi"],
             excludes=["PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Sumi", console=False)
bundle = COLLECT(exe, a.binaries, a.datas, name="Sumi")
