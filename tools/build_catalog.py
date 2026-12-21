#!/usr/bin/env python3
"""Сборка статического каталога плагинов для GitHub Pages.

Генерирует:
- site/index.html (копия web/index.html)
- site/index.json
- site/plugins/<name>/<name>-<version>.zip
- site/plugins/<name>/README.md (если есть)
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Any

try:
    import yaml
except Exception:  # pragma: no cover
    yaml = None


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_manifest(plugin_dir: Path) -> dict[str, Any]:
    manifest_path = plugin_dir / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{manifest_path}: manifest root must be a mapping")
    return data


def iter_plugin_files(plugin_dir: Path) -> list[Path]:
    files: list[Path] = []
    for root, dirs, filenames in os.walk(plugin_dir, followlinks=False):
        root_path = Path(root)
        dirs[:] = sorted([d for d in dirs if not d.startswith(".") and not (root_path / d).is_symlink()])
        for name in sorted(filenames):
            p = root_path / name
            if name.startswith(".") or p.is_symlink():
                continue
            rel = p.relative_to(plugin_dir)
            # allowlist
            if len(rel.parts) == 1:
                if rel.name in {"manifest.yaml", "README.md", "LICENSE", "CHANGELOG.md"}:
                    files.append(p)
            else:
                if rel.parts[0] == "quests" and p.suffix.lower() == ".xml":
                    files.append(p)
    return files


def build_zip(plugin_dir: Path, out_zip: Path) -> None:
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    files = iter_plugin_files(plugin_dir)
    # deterministic zip
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for p in files:
            rel = p.relative_to(plugin_dir).as_posix()
            data = p.read_bytes()
            info = zipfile.ZipInfo(rel)
            info.date_time = (1980, 1, 1, 0, 0, 0)
            info.compress_type = zipfile.ZIP_DEFLATED
            # regular file perms
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            zf.writestr(info, data)


def pick_category(manifest: dict[str, Any]) -> str | list[str]:
    if isinstance(manifest.get("category"), str) and manifest["category"].strip():
        return manifest["category"].strip()
    tags = manifest.get("tags")
    if isinstance(tags, list):
        clean = [t.strip() for t in tags if isinstance(t, str) and t.strip()]
        if clean:
            return clean
    # fallback: first block category
    blocks = manifest.get("blocks")
    if isinstance(blocks, list):
        for b in blocks:
            if isinstance(b, dict) and isinstance(b.get("category"), str) and b["category"].strip():
                return b["category"].strip()
    return "без категории"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Build QuestForge plugin catalog site")
    parser.add_argument("--root", default="plugins", help="Папка с плагинами")
    parser.add_argument("--out", default="site", help="Папка вывода сайта")
    parser.add_argument("--web", default="web", help="Папка с шаблоном сайта (index.html)")
    parser.add_argument("--base-url", default="", help="Базовый URL (необязательно, для информации)")
    parser.add_argument("--repo", default="", help="URL репозитория (опционально)")
    args = parser.parse_args(argv)

    if yaml is None:
        print("PyYAML is required: pip install pyyaml", file=sys.stderr)
        return 2

    root = Path(args.root)
    out = Path(args.out)
    web = Path(args.web)

    if out.exists():
        shutil.rmtree(out)
    (out / "plugins").mkdir(parents=True, exist_ok=True)

    # Copy web template
    index_src = web / "index.html"
    if not index_src.exists():
        print(f"Template not found: {index_src}", file=sys.stderr)
        return 2
    shutil.copy2(index_src, out / "index.html")

    plugins: list[dict[str, Any]] = []
    plugin_dirs = sorted([p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")]) if root.exists() else []

    for plugin_dir in plugin_dirs:
        manifest = load_manifest(plugin_dir)
        name = str(manifest.get("name", plugin_dir.name)).strip()
        version = str(manifest.get("version", "0.0.0")).strip()
        author = str(manifest.get("author", "")).strip()
        description = str(manifest.get("description", "")).strip()

        zip_name = f"{name}-{version}.zip"
        zip_rel = f"plugins/{name}/{zip_name}"
        zip_path = out / zip_rel
        build_zip(plugin_dir, zip_path)

        # copy README for site detail view
        readme_src = plugin_dir / "README.md"
        readme_rel = ""
        if readme_src.exists():
            readme_rel = f"plugins/{name}/README.md"
            shutil.copy2(readme_src, out / readme_rel)

        entry: dict[str, Any] = {
            "name": name,
            "version": version,
            "author": author,
            "description": description,
            "category": pick_category(manifest),
            "download": zip_rel,
            "sha256": sha256_file(zip_path),
            "size": zip_path.stat().st_size,
        }
        if readme_rel:
            entry["readme"] = readme_rel
        if isinstance(manifest.get("homepage"), str) and manifest["homepage"].strip():
            entry["homepage"] = manifest["homepage"].strip()
        plugins.append(entry)
        print(f"Built {name} {version} -> {zip_rel}")

    index = {
        "format": "questforge-plugin-index",
        "version": 1,
        "generatedAt": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "plugins": plugins,
    }
    if args.repo:
        index["repository"] = args.repo

    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nCatalog built: {len(plugins)} plugin(s) -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
