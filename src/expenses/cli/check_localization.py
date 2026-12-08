import ast
import json
import re
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from string import Formatter

ROOT = Path(__file__).resolve().parents[3]
WEB_FIELDS = re.compile(r"\{(\w+)\}")
SWIFT_SPECIFIER = re.compile(
    r"%%|%(?:(?P<position>[1-9]\d*)\$)?"
    r"(?P<kind>[-+#0']*\d*(?:\.\d+)?(?:hh|ll|[hljztL])?[@diouxXfFeEgGaAcsp])"
)


# Skip comments and unrelated string literals before checking simple UI calls.
SWIFT_UI_LITERAL = re.compile(
    r'//[^\n]*|/\*[\s\S]*?\*/|(?P<raw>#+)(?:"""[\s\S]*?"""|"[^\n]*?")(?P=raw)'
    r'|"""[\s\S]*?"""'
    r"|(?<!\w)(?:AppLanguage\.text|Text|Label|Button|navigationTitle|accessibilityLabel)"
    r'\s*\(\s*"(?P<key>[^"\\\n]*)"\s*(?=[,)])'
    r'|"(?:\\[^\n]|[^"\\\n])*"'
)


def _swift_fields(message: str) -> Counter[tuple[int, str]]:
    fields = Counter()
    direct = 0
    positional = False
    for match in SWIFT_SPECIFIER.finditer(message):
        kind = match["kind"]
        if kind is None:
            continue
        position = match["position"]
        if position is None:
            direct += 1
        else:
            positional = True
        fields[(int(position) if position else direct, kind)] += 1
    if positional and direct:
        raise ValueError(
            f"Mixed positional and sequential Swift placeholders in {message!r}"
        )
    return fields


def _check_json(path: Path, fields: Callable[[str], Counter[str]]) -> dict[str, str]:
    messages = json.loads(path.read_text(encoding="utf-8"))
    for source, german in messages.items():
        _check_message(path, source, german, fields)
    return messages


def _check_message[T](
    path: Path, source: str, german: str | None, fields: Callable[[str], Counter[T]]
) -> None:
    if german is None or (source.strip() and not german.strip()):
        raise ValueError(
            f"{path.relative_to(ROOT)}: missing German translation for {source!r}"
        )
    if fields(source) != fields(german):
        raise ValueError(
            f"{path.relative_to(ROOT)}: German placeholders differ for {source!r}"
        )


def _python_messages(node: ast.expr) -> Iterator[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.value
    if isinstance(node, ast.IfExp):
        yield from _python_messages(node.body)
        yield from _python_messages(node.orelse)


def _check_backend() -> None:
    src = ROOT / "src/expenses"
    catalog = src / "core/de.json"
    german = _check_json(
        catalog,
        lambda text: Counter(
            field for _, field, _, _ in Formatter().parse(text) if field is not None
        ),
    )
    for path in sorted(src.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            if node.func.id == "translate" and node.args:
                sources = node.args[:1]
            elif node.func.id == "HTTPException":
                sources = [arg.value for arg in node.keywords if arg.arg == "detail"]
            else:
                continue
            for source in sources:
                for message in _python_messages(source):
                    if message not in german:
                        raise ValueError(
                            f"{path.relative_to(ROOT)}:{node.lineno}: missing German translation for {message!r}"
                        )


def _check_swift(path: Path) -> set[str]:
    catalog = json.loads(path.read_text(encoding="utf-8"))
    for key, entry in catalog["strings"].items():
        if (
            entry.get("shouldTranslate") is False
            or entry.get("extractionState") == "stale"
        ):
            continue
        localizations = entry.get("localizations", {})
        english = (
            localizations.get(catalog["sourceLanguage"], {})
            .get("stringUnit", {})
            .get("value", key)
        )
        german = localizations.get("de", {}).get("stringUnit", {})
        _check_message(
            path,
            english,
            german.get("value") if german.get("state") == "translated" else None,
            _swift_fields,
        )
    return {
        key
        for key, entry in catalog["strings"].items()
        if entry.get("extractionState") != "stale"
    }


def _check_swift_sources(src: Path, keys: set[str]) -> None:
    for path in sorted(src.rglob("*.swift")):
        source = path.read_text(encoding="utf-8")
        for match in SWIFT_UI_LITERAL.finditer(source):
            key = match["key"]
            if key is not None and key not in keys:
                lineno = source.count("\n", 0, match.start()) + 1
                raise ValueError(
                    f"{path.relative_to(ROOT)}:{lineno}: missing iOS catalog key {key!r}"
                )


def main() -> None:
    try:
        _check_json(
            ROOT / "ui/src/i18n/de.json", lambda text: Counter(WEB_FIELDS.findall(text))
        )
        _check_backend()
        swift = ROOT / "ios/ExpensesApp/ExpensesApp"
        keys = _check_swift(swift / "Localizable.xcstrings")
        _check_swift_sources(swift, keys)
        _check_swift(swift / "InfoPlist.xcstrings")
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()
