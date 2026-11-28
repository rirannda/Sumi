"""A persistent native compiler process keeps layout work off the GUI thread."""
from pathlib import Path
import tempfile


def compile_snapshot(root, path, source, fonts):
    import typst
    path = Path(path)
    if path.read_text(encoding="utf-8-sig") == source:
        return typst.compile(path, root=root, font_paths=fonts)
    # Keep relative imports at the edited document's directory, including for
    # nested documents. Never replace the real source just to preview an edit.
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".sumi-", suffix=".typ", delete=False) as f:
        snapshot = Path(f.name)
    try:
        snapshot.write_text(source, encoding="utf-8")
        return typst.compile(snapshot, root=root, font_paths=fonts)
    except typst.TypstError as exc:
        raise ValueError(exc.diagnostic.replace(snapshot.name, path.name)) from exc
    finally:
        snapshot.unlink(missing_ok=True)


def compiler_loop(pipe):
    import typst
    fonts = typst.Fonts()
    while True:
        try:
            request = pipe.recv()
        except EOFError:
            return
        if request is None:
            return
        seq, root, path, source = request
        try:
            if path is None:
                data = typst.compile(source.encode(), format="svg", font_paths=fonts)
                if isinstance(data, list):
                    data = data[0]
            else:
                data = compile_snapshot(root, path, source, fonts)
            pipe.send((seq, data, ""))
        except Exception as exc:
            pipe.send((seq, b"", getattr(exc, "diagnostic", str(exc))))
