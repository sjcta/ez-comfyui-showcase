#!/usr/bin/env python3
"""Compose a character card from named image files and a layout JSON."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = ROOT / "deploy" / "comfyui" / "ComfyUI-EZ-Character-Card"
sys.path.insert(0, str(PACKAGE_ROOT))

from ez_character_card.composer import load_layout, save_character_card  # noqa: E402


def _image_map(values: list[str]) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for value in values:
        if "=" not in value:
            raise ValueError(f"image assignment must use slot=path: {value}")
        name, raw_path = value.split("=", 1)
        path = Path(raw_path).expanduser()
        if not path.is_file():
            raise FileNotFoundError(path)
        result[name.strip()] = path
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--layout", type=Path, default=None, help="layout JSON; bundled layout is the default")
    parser.add_argument("--output", type=Path, default=None, help="output PNG path")
    parser.add_argument("--title", default="CHARACTER DESIGN SHEET")
    parser.add_argument("--notes", default="")
    parser.add_argument(
        "--image",
        action="append",
        default=[],
        metavar="SLOT=PATH",
        help="repeat for hero/body_left/body_right/body_back/face_front/face_left/face_right/face_back",
    )
    args = parser.parse_args()

    spec = load_layout(args.layout)
    images = _image_map(args.image)
    if not images:
        base = args.layout.parent if args.layout else Path.cwd()
        for slot in spec["slots"]:
            raw = str(slot.get("image", "")).strip()
            if raw:
                path = Path(raw)
                images[slot["name"]] = path if path.is_absolute() else base / path
    output = args.output or Path(spec.get("output", "character_card.png"))
    saved = save_character_card(spec, images, output, title=args.title, notes=args.notes)
    print(saved)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
