#!/usr/bin/env python3
"""Валидатор плагинов QuestForge.

Проверяет структуру, манифест, пути и базовую безопасность.
Ничего из plugins/ не исполняется.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

try:
    import yaml
except Exception:  # pragma: no cover
    yaml = None

ALLOWED_ROOT_FILES = {"manifest.yaml"}
ALLOWED_OPTIONAL_TEXT = {"README.md", "LICENSE", "CHANGELOG.md"}
ALLOWED_EXTENSIONS = {".xml"}
MANIFEST_NAME = "manifest.yaml"

MAX_MANIFEST_BYTES = 256 * 1024
MAX_XML_BYTES = 1024 * 1024
MAX_TEXT_BYTES = 256 * 1024
MAX_PLUGIN_BYTES = 5 * 1024 * 1024
MAX_FILES = 100
MAX_BLOCKS = 200
MAX_ATTRIBUTES_PER_BLOCK = 50
MAX_NAME_LEN = 64
MAX_DESCRIPTION_LEN = 500
MAX_EXPAND_LEN = 64 * 1024

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
SUSPICIOUS_PATTERNS = [
    re.compile(r"<\s*script\b", re.IGNORECASE),
    re.compile(r"javascript\s*:", re.IGNORECASE),
    re.compile(r"\bon[a-z]+\s*=", re.IGNORECASE),
    re.compile(r"data\s*:\s*text/html", re.IGNORECASE),
]


class ValidationError(Exception):
    pass


def err(errors: list[str], path: Path | str, message: str) -> None:
    errors.append(f"{path}: {message}")


def is_text_name(name: str) -> bool:
    return name in ALLOWED_OPTIONAL_TEXT or name.lower().endswith(".xml") or name.lower().endswith(".md") or name.lower().endswith(".yaml") or name.lower().endswith(".yml")


def read_bytes(path: Path, errors: list[str], limit: int) -> bytes | None:
    try:
        size = path.stat().st_size
    except OSError as e:
        err(errors, path, f"не удалось прочитать файл: {e}")
        return None
    if size > limit:
        err(errors, path, f"файл слишком большой ({size} байт, лимит {limit})")
        return None
    try:
        return path.read_bytes()
    except OSError as e:
        err(errors, path, f"не удалось прочитать файл: {e}")
        return None


def read_text(path: Path, errors: list[str], limit: int) -> str | None:
    data = read_bytes(path, errors, limit)
    if data is None:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as e:
        err(errors, path, f"файл должен быть в UTF-8: {e}")
        return None


def check_symlinks(plugin_dir: Path, errors: list[str]) -> None:
    for root, dirs, files in os.walk(plugin_dir, followlinks=False):
        root_path = Path(root)
        for name in dirs + files:
            p = root_path / name
            if p.is_symlink():
                err(errors, p, "symlink запрещён")


def collect_files(plugin_dir: Path, errors: list[str]) -> list[Path]:
    files: list[Path] = []
    for root, dirs, filenames in os.walk(plugin_dir, followlinks=False):
        root_path = Path(root)
        # skip hidden dirs
        for d in list(dirs):
            if d.startswith("."):
                err(errors, root_path / d, "скрытые папки запрещены")
                dirs.remove(d)
        for name in filenames:
            p = root_path / name
            if name.startswith("."):
                err(errors, p, "скрытые файлы запрещены")
                continue
            files.append(p)
    return files


def validate_allowed_files(plugin_dir: Path, files: list[Path], errors: list[str]) -> None:
    for p in files:
        rel = p.relative_to(plugin_dir)
        parts = rel.parts
        if len(parts) == 1:
            name = parts[0]
            if name == MANIFEST_NAME:
                continue
            if name in ALLOWED_OPTIONAL_TEXT:
                continue
            # allow other manifest aliases? no, be strict
            if name.lower() in {"manifest.yml", "plugin.yaml", "plugin.yml"}:
                err(errors, p, f"используйте каноническое имя {MANIFEST_NAME}")
                continue
            err(errors, p, "недопустимый файл в корне плагина (разрешены manifest.yaml, README.md, LICENSE, CHANGELOG.md)")
            continue

        # nested files: only quests/*.xml (and subdirs under quests)
        if parts[0] != "quests":
            err(errors, p, "вложенные файлы разрешены только внутри папки quests/")
            continue
        if p.suffix.lower() not in ALLOWED_EXTENSIONS:
            err(errors, p, "в quests/ разрешены только .xml файлы")
            continue


def validate_sizes(plugin_dir: Path, files: list[Path], errors: list[str]) -> int:
    total = 0
    if len(files) > MAX_FILES:
        err(errors, plugin_dir, f"слишком много файлов ({len(files)}, лимит {MAX_FILES})")
    for p in files:
        try:
            size = p.stat().st_size
        except OSError as e:
            err(errors, p, f"не удалось получить размер: {e}")
            continue
        total += size
        rel = p.relative_to(plugin_dir)
        if rel.name == MANIFEST_NAME:
            limit = MAX_MANIFEST_BYTES
        elif p.suffix.lower() == ".xml":
            limit = MAX_XML_BYTES
        else:
            limit = MAX_TEXT_BYTES
        if size > limit:
            err(errors, p, f"файл слишком большой ({size} байт, лимит {limit})")
    if total > MAX_PLUGIN_BYTES:
        err(errors, plugin_dir, f"плагин слишком большой ({total} байт, лимит {MAX_PLUGIN_BYTES})")
    return total


def load_manifest(plugin_dir: Path, errors: list[str]) -> dict[str, Any] | None:
    manifest_path = plugin_dir / MANIFEST_NAME
    if not manifest_path.exists():
        # check aliases for clearer message
        for alias in ["manifest.yml", "plugin.yaml", "plugin.yml"]:
            if (plugin_dir / alias).exists():
                err(errors, plugin_dir / alias, f"переименуйте манифест в {MANIFEST_NAME}")
                return None
        err(errors, plugin_dir, f"не найден {MANIFEST_NAME}")
        return None

    if yaml is None:
        err(errors, manifest_path, "PyYAML не установлен (pip install pyyaml)")
        return None

    text = read_text(manifest_path, errors, MAX_MANIFEST_BYTES)
    if text is None:
        return None

    try:
        data = yaml.safe_load(text)
    except Exception as e:
        err(errors, manifest_path, f"ошибка YAML: {e}")
        return None

    if not isinstance(data, dict):
        err(errors, manifest_path, "корень manifest.yaml должен быть объектом (mapping)")
        return None
    return data


def expect_str(data: dict[str, Any], key: str, errors: list[str], manifest_path: Path, required: bool = True, max_len: int | None = None) -> str | None:
    if key not in data:
        if required:
            err(errors, manifest_path, f"отсутствует обязательное поле '{key}'")
        return None
    val = data[key]
    if not isinstance(val, str):
        err(errors, manifest_path, f"поле '{key}' должно быть строкой")
        return None
    val = val.strip()
    if required and not val:
        err(errors, manifest_path, f"поле '{key}' не должно быть пустым")
        return None
    if max_len is not None and len(val) > max_len:
        err(errors, manifest_path, f"поле '{key}' слишком длинное ({len(val)}, лимит {max_len})")
    return val


def validate_manifest(plugin_dir: Path, data: dict[str, Any], errors: list[str]) -> None:
    manifest_path = plugin_dir / MANIFEST_NAME
    allowed_keys = {"name", "version", "author", "description", "blocks", "quests", "homepage", "license", "tags"}
    for key in data.keys():
        if key not in allowed_keys:
            err(errors, manifest_path, f"неизвестное поле '{key}'")

    name = expect_str(data, "name", errors, manifest_path, required=True, max_len=MAX_NAME_LEN)
    version = expect_str(data, "version", errors, manifest_path, required=True, max_len=64)
    expect_str(data, "author", errors, manifest_path, required=True, max_len=128)
    expect_str(data, "description", errors, manifest_path, required=True, max_len=MAX_DESCRIPTION_LEN)
    expect_str(data, "homepage", errors, manifest_path, required=False, max_len=300)
    expect_str(data, "license", errors, manifest_path, required=False, max_len=128)

    if name is not None:
        if not NAME_RE.match(name):
            err(errors, manifest_path, "поле 'name' должно быть в формате [a-z0-9][a-z0-9._-]* (латиница/цифры/.-_)")
        if name != plugin_dir.name:
            err(errors, manifest_path, f"поле 'name' ('{name}') должно совпадать с именем папки ('{plugin_dir.name}')")

    if version is not None and not SEMVER_RE.match(version):
        err(errors, manifest_path, "поле 'version' должно быть в формате SemVer (например 1.0.0)")

    if "tags" in data:
        tags = data["tags"]
        if not isinstance(tags, list) or not all(isinstance(t, str) and t.strip() for t in tags):
            err(errors, manifest_path, "поле 'tags' должно быть списком непустых строк")
        elif len(tags) > 20:
            err(errors, manifest_path, "слишком много tags (лимит 20)")

    validate_blocks(data, manifest_path, errors)
    validate_quests(plugin_dir, data, manifest_path, errors)


def validate_blocks(data: dict[str, Any], manifest_path: Path, errors: list[str]) -> None:
    if "blocks" not in data:
        return
    blocks = data["blocks"]
    if not isinstance(blocks, list):
        err(errors, manifest_path, "поле 'blocks' должно быть списком")
        return
    if len(blocks) > MAX_BLOCKS:
        err(errors, manifest_path, f"слишком много blocks ({len(blocks)}, лимит {MAX_BLOCKS})")
        return

    seen: set[str] = set()
    for i, block in enumerate(blocks):
        ctx = f"{manifest_path}: blocks[{i}]"
        if not isinstance(block, dict):
            err(errors, ctx, "блок должен быть объектом")
            continue
        allowed = {"name", "ru", "category", "description", "attributes", "attrs", "expand", "kind"}
        for k in block.keys():
            if k not in allowed:
                err(errors, ctx, f"неизвестное поле '{k}'")
        bname = block.get("name")
        if not isinstance(bname, str) or not bname.strip():
            err(errors, ctx, "обязательное строковое поле 'name'")
        else:
            bname = bname.strip()
            if len(bname) > MAX_NAME_LEN:
                err(errors, ctx, f"name слишком длинный (лимит {MAX_NAME_LEN})")
            if bname in seen:
                err(errors, ctx, f"дублируется имя блока '{bname}'")
            seen.add(bname)
        expand = block.get("expand")
        if not isinstance(expand, str) or not expand.strip():
            err(errors, ctx, "обязательное строковое поле 'expand'")
        else:
            if len(expand) > MAX_EXPAND_LEN:
                err(errors, ctx, f"expand слишком длинный ({len(expand)}, лимит {MAX_EXPAND_LEN})")
            scan_suspicious(expand, ctx, errors)
        for opt_key in ("ru", "category", "description", "kind"):
            if opt_key in block and not isinstance(block[opt_key], str):
                err(errors, ctx, f"поле '{opt_key}' должно быть строкой")
        if "attrs" in block and "attributes" in block:
            err(errors, ctx, "используйте только одно поле: 'attrs' или 'attributes'")
        attrs = block.get("attrs") if "attrs" in block else block.get("attributes")
        if attrs is not None:
            if not isinstance(attrs, list):
                err(errors, ctx, "поле атрибутов должно быть списком")
            else:
                if len(attrs) > MAX_ATTRIBUTES_PER_BLOCK:
                    err(errors, ctx, f"слишком много attributes (лимит {MAX_ATTRIBUTES_PER_BLOCK})")
                seen_keys: set[str] = set()
                for j, attr in enumerate(attrs):
                    actx = f"{ctx}.attrs[{j}]"
                    if not isinstance(attr, dict):
                        err(errors, actx, "attribute должен быть объектом")
                        continue
                    allowed_attr = {"key", "ru", "type", "required", "default", "options"}
                    for k in attr.keys():
                        if k not in allowed_attr:
                            err(errors, actx, f"неизвестное поле '{k}'")
                    key = attr.get("key")
                    if not isinstance(key, str) or not key.strip():
                        err(errors, actx, "обязательное строковое поле 'key'")
                    else:
                        key = key.strip()
                        if key in seen_keys:
                            err(errors, actx, f"дублируется key '{key}'")
                        seen_keys.add(key)
                    atype = attr.get("type")
                    if not isinstance(atype, str) or not atype.strip():
                        err(errors, actx, "обязательное строковое поле 'type'")
                    if "required" in attr and not isinstance(attr["required"], bool):
                        err(errors, actx, "поле 'required' должно быть boolean")
                    if "options" in attr and not isinstance(attr["options"], list):
                        err(errors, actx, "поле 'options' должно быть списком")


def scan_suspicious(text: str, ctx: str, errors: list[str]) -> None:
    for pat in SUSPICIOUS_PATTERNS:
        if pat.search(text):
            err(errors, ctx, f"обнаружен подозрительный фрагмент ({pat.pattern}); плагины не должны содержать активный контент")
            return


def validate_quests(plugin_dir: Path, data: dict[str, Any], manifest_path: Path, errors: list[str]) -> None:
    if "quests" not in data:
        return
    quests = data["quests"]
    if not isinstance(quests, list):
        err(errors, manifest_path, "поле 'quests' должно быть списком строк")
        return
    seen: set[str] = set()
    for i, item in enumerate(quests):
        ctx = f"{manifest_path}: quests[{i}]"
        if not isinstance(item, str) or not item.strip():
            err(errors, ctx, "путь квеста должен быть непустой строкой")
            continue
        rel = item.strip()
        if rel in seen:
            err(errors, ctx, f"дублируется путь '{rel}'")
            continue
        seen.add(rel)
        validate_relative_path(plugin_dir, rel, ctx, errors, require_xml=True)


def validate_relative_path(plugin_dir: Path, rel: str, ctx: str, errors: list[str], require_xml: bool = False) -> Path | None:
    if "\\" in rel:
        err(errors, ctx, "используйте '/' вместо '\\' в путях")
        return None
    if rel.startswith("/"):
        err(errors, ctx, "абсолютные пути запрещены")
        return None
    # normalize
    p = Path(rel)
    if any(part in {"..", ""} for part in p.parts):
        err(errors, ctx, "path traversal/пустые сегменты запрещены")
        return None
    if p.is_absolute():
        err(errors, ctx, "абсолютные пути запрещены")
        return None
    full = (plugin_dir / p).resolve()
    base = plugin_dir.resolve()
    try:
        full.relative_to(base)
    except Exception:
        err(errors, ctx, "путь выходит за пределы папки плагина")
        return None
    if require_xml and full.suffix.lower() != ".xml":
        err(errors, ctx, "файл квеста должен иметь расширение .xml")
        return None
    if not full.exists():
        err(errors, ctx, f"файл не найден: {rel}")
        return None
    if not full.is_file():
        err(errors, ctx, f"ожидается файл: {rel}")
        return None
    return full


def validate_xml_files(plugin_dir: Path, files: list[Path], errors: list[str]) -> None:
    for p in files:
        if p.suffix.lower() != ".xml":
            continue
        text = read_text(p, errors, MAX_XML_BYTES)
        if text is None:
            continue
        scan_suspicious(text, str(p), errors)
        try:
            ET.fromstring(text)
        except Exception as e:
            err(errors, p, f"некорректный XML: {e}")


def validate_text_files(files: list[Path], errors: list[str]) -> None:
    for p in files:
        if p.suffix.lower() in {".md", ".yaml", ".yml"} or p.name in ALLOWED_OPTIONAL_TEXT:
            limit = MAX_MANIFEST_BYTES if p.suffix.lower() in {".yaml", ".yml"} else MAX_TEXT_BYTES
            read_text(p, errors, limit)


def validate_plugin(plugin_dir: Path) -> list[str]:
    errors: list[str] = []
    plugin_dir = plugin_dir.resolve()
    if not plugin_dir.exists():
        return [f"{plugin_dir}: папка не найдена"]
    if not plugin_dir.is_dir():
        return [f"{plugin_dir}: ожидается папка плагина"]
    if not NAME_RE.match(plugin_dir.name):
        err(errors, plugin_dir, "имя папки должно быть в формате [a-z0-9][a-z0-9._-]*")

    check_symlinks(plugin_dir, errors)
    files = collect_files(plugin_dir, errors)
    validate_allowed_files(plugin_dir, files, errors)
    validate_sizes(plugin_dir, files, errors)
    data = load_manifest(plugin_dir, errors)
    if data is not None:
        validate_manifest(plugin_dir, data, errors)
    validate_text_files(files, errors)
    validate_xml_files(plugin_dir, files, errors)
    return errors


def find_plugins(root: Path) -> list[Path]:
    if not root.exists():
        return []
    return sorted([p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")])


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Validate QuestForge plugin packages")
    parser.add_argument("paths", nargs="*", help="Папки плагинов для проверки")
    parser.add_argument("--all", action="store_true", help="Проверить все плагины в --root")
    parser.add_argument("--root", default="plugins", help="Корневая папка с плагинами (по умолчанию: plugins)")
    args = parser.parse_args(argv)

    targets: list[Path] = []
    if args.all:
        targets = find_plugins(Path(args.root))
        if not targets:
            print(f"No plugins found in {args.root}")
            return 0
    for p in args.paths:
        targets.append(Path(p))

    if not targets:
        parser.error("Укажите пути к плагинам или --all")

    # de-dup
    uniq: list[Path] = []
    seen: set[Path] = set()
    for t in targets:
        r = t.resolve()
        if r not in seen:
            uniq.append(t)
            seen.add(r)
    targets = uniq

    all_errors: list[str] = []
    seen_names: dict[str, Path] = {}

    for plugin_dir in targets:
        errors = validate_plugin(plugin_dir)
        # global name uniqueness check (best effort)
        manifest = plugin_dir / MANIFEST_NAME
        if manifest.exists() and yaml is not None:
            try:
                data = yaml.safe_load(manifest.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("name"), str):
                    name = data["name"].strip()
                    if name:
                        if name in seen_names and seen_names[name].resolve() != plugin_dir.resolve():
                            errors.append(f"{manifest}: имя плагина '{name}' уже используется в {seen_names[name]}")
                        else:
                            seen_names[name] = plugin_dir
            except Exception:
                pass

        if errors:
            print(f"FAIL {plugin_dir}")
            for e in errors:
                print(f"  - {e}")
            all_errors.extend(errors)
        else:
            print(f"OK   {plugin_dir}")

    if all_errors:
        print(f"\n{len(all_errors)} error(s) found")
        return 1

    print(f"\nAll {len(targets)} plugin(s) passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
