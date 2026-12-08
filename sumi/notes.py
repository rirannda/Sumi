"""Note presets, directory/file creation, template rendering, and commit message helpers."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re

from .core import install_highlighter, new_source

JST = timezone(timedelta(hours=9))
PERIODS = (1, 2, 3, 4)
ORDINALS = {1: "1st", 2: "2nd", 3: "3rd", 4: "4th"}
MONTHS = (
    "",
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")


@dataclass(frozen=True)
class SubjectPreset:
    name: str
    slug: str

    @property
    def display(self) -> str:
        return f"{self.name}({self.slug})"


def jst_today() -> date:
    return datetime.now(JST).date()


def period_ordinal(period: int) -> str:
    if period not in ORDINALS:
        raise ValueError(f"時限は 1〜4 の範囲で指定してください: {period}")
    return ORDINALS[period]


def validate_slug(slug: str) -> str:
    if not isinstance(slug, str) or slug in (".", "..") or not SLUG_RE.fullmatch(slug):
        raise ValueError(f"科目の英語名 (slug) が不正です: {slug!r}")
    return slug


def load_presets(root: Path) -> tuple[list[SubjectPreset], str | None]:
    """Load subject presets from `<root>/presets.json`.

    Canonical format:
    ```json
    {
      "subjects": [
        { "name": "数学", "slug": "math" }
      ]
    }
    ```
    """
    path = root / "presets.json"
    if not path.is_file():
        return [], "プロジェクトルートに presets.json がありません。"
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        return [], f"presets.json を読み込めませんでした: {exc}"

    items = raw.get("subjects") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return [], 'presets.json は {"subjects": [{"name": "数学", "slug": "math"}]} の形式で指定してください。'

    presets: list[SubjectPreset] = []
    seen_slugs: set[str] = set()
    for idx, entry in enumerate(items):
        if not isinstance(entry, dict):
            return [], f"presets.json の {idx + 1} 番目の項目がオブジェクトではありません。"
        name = entry.get("name")
        slug = entry.get("slug")
        if not isinstance(name, str) or not name.strip():
            return [], f"presets.json の {idx + 1} 番目の name が不正です。"
        try:
            validate_slug(slug)
        except ValueError as exc:
            return [], f"presets.json の {idx + 1} 番目: {exc}"
        if slug in seen_slugs:
            continue
        seen_slugs.add(slug)
        presets.append(SubjectPreset(name=name.strip(), slug=slug))

    if not presets:
        return [], "presets.json に科目プリセットが登録されていません。"
    return presets, None


def note_paths(root: Path, slug: str, note_date: date) -> tuple[Path, Path, Path]:
    validate_slug(slug)
    note_dir = root / slug / note_date.isoformat()
    assets_dir = note_dir / "assets"
    note_file = note_dir / f"{slug}.typ"
    return note_dir, assets_dir, note_file


def render_note_template(
    template: str | None,
    *,
    subject: SubjectPreset,
    period: int,
    note_date: date,
    use_hl: bool = False,
) -> str:
    ordinal = period_ordinal(period)
    variables = {
        "subject": subject.slug,
        "subject_name": subject.name,
        "subject_display": subject.display,
        "period": str(period),
        "period_label": f"{period}限",
        "period_ordinal": ordinal,
        "date": note_date.isoformat(),
        "year": f"{note_date.year:04d}",
        "month": f"{note_date.month:02d}",
        "day": f"{note_date.day:02d}",
        "date_en": f"{MONTHS[note_date.month]} {note_date.day:02d}",
    }
    if template is not None:
        rendered = PLACEHOLDER_RE.sub(lambda m: variables.get(m[1], m[0]), template)
        return new_source(use_hl, rendered)
    default_body = (
        '#set text(lang: "ja", font: ("Libertinus Serif", "Noto Serif CJK JP", "Yu Mincho", "MS Mincho"))\n\n'
        f'#let subject = {json.dumps(subject.name, ensure_ascii=False)}\n'
        f'#let date = "{note_date.isoformat()}"\n'
        f"#let period = {period}\n\n"
        f"= {subject.name} ({note_date.isoformat()} {period}限)\n\n"
    )
    return new_source(use_hl, default_body)


def create_note(
    root: Path,
    *,
    subject: SubjectPreset,
    period: int,
    note_date: date,
    template: str | None = None,
    use_hl: bool = False,
) -> Path:
    _, assets_dir, note_file = note_paths(root, subject.slug, note_date)
    if note_file.exists():
        raise FileExistsError("同名のノートファイルが既に存在します。")
    assets_dir.mkdir(parents=True, exist_ok=True)
    if use_hl:
        install_highlighter(root)
    content = render_note_template(
        template,
        subject=subject,
        period=period,
        note_date=note_date,
        use_hl=use_hl,
    )
    with note_file.open("x", encoding="utf-8") as stream:
        stream.write(content)
    return note_file


def format_note_commit_message(note_date: date, period: int) -> str:
    return f"{MONTHS[note_date.month]} {note_date.day:02d} {period_ordinal(period)} pd"


def infer_note_metadata(
    path: Path | None,
    text: str = "",
    stored: dict | None = None,
) -> tuple[date, int]:
    """Determine (date, period) for a note file from stored metadata, path, or source text."""
    resolved_date: date | None = None
    resolved_period: int | None = None

    if isinstance(stored, dict):
        raw_date = stored.get("date")
        if isinstance(raw_date, str):
            try:
                resolved_date = date.fromisoformat(raw_date)
            except ValueError:
                pass
        raw_period = stored.get("period")
        if isinstance(raw_period, int) and raw_period in ORDINALS:
            resolved_period = raw_period

    if resolved_date is None and path is not None:
        for candidate in (path.parent.name, path.stem):
            match = DATE_RE.search(candidate)
            if match:
                try:
                    resolved_date = date.fromisoformat(match[1])
                    break
                except ValueError:
                    pass

    if resolved_date is None:
        resolved_date = jst_today()

    if resolved_period is None and text:
        for pattern in (
            r"#let\s+period\s*=\s*([1-4])\b",
            r"period\s*:\s*([1-4])\b",
            r"([1-4])\s*限",
            r"([1-4])(?:st|nd|rd|th)\s*pd\b",
        ):
            match = re.search(pattern, text)
            if match:
                resolved_period = int(match[1])
                break

    if resolved_period is None:
        resolved_period = 1

    return resolved_date, resolved_period
