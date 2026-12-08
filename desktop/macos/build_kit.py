"""Package the built EuroPortfolio frontend and the macOS developer installer."""

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

KIT = Path(__file__).resolve().parent
PROJECT = KIT.parents[1]
TITLE = "EuroPortfolio-macOS-Developer-Kit"
STATIC_SUFFIXES = {".avif", ".css", ".html", ".ico", ".jpeg", ".jpg", ".js", ".mjs", ".png", ".svg", ".webp", ".woff", ".woff2"}


def kit_files() -> list[tuple[Path, Path]]:
    dist = PROJECT / "frontend" / "dist"
    if not (dist / "index.html").is_file():
        raise ValueError("Build the frontend with npm --prefix frontend run build first.")

    files = [
        (KIT / name, Path(name))
        for name in ("README.md", "Info.plist", "AppIcon.icns", "EuroPortfolio.swift", "install.sh")
    ]
    files.append((PROJECT / "LICENSE", Path("LICENSE")))
    files.append((KIT / "server.py", Path("payload/server.py")))
    for path in sorted((PROJECT / "backend").glob("*.py")):
        files.append((path, Path("payload") / path.relative_to(PROJECT)))
    for path in sorted((PROJECT / "backend" / "app").rglob("*.py")):
        files.append((path, Path("payload") / path.relative_to(PROJECT)))
    files.append((PROJECT / "backend" / "requirements.txt", Path("payload/backend/requirements.txt")))
    for path in sorted(dist.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() not in STATIC_SUFFIXES:
            raise ValueError(f"Unexpected file in the frontend build: {path.relative_to(dist)}")
        files.append((path, Path("payload") / path.relative_to(PROJECT)))

    for source, _ in files:
        if not source.is_file() or source.is_symlink() or source.resolve() != source:
            raise ValueError(f"Expected a regular project file at {source}")
    return files


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Path for the ZIP archive")
    options = parser.parse_args()
    output = options.output.expanduser().absolute()
    try:
        files = kit_files()
        output.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile(output, "x", compression=ZIP_DEFLATED, compresslevel=9) as archive:
            for source, destination in files:
                archive.write(source, (Path(TITLE) / destination).as_posix())
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(output)


if __name__ == "__main__":
    main()
