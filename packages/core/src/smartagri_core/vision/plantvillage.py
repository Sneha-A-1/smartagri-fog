"""Build an upload-ready ZIP from a local copy of the PlantVillage dataset, with leaf groups.

PlantVillage (Hughes & Salathé 2015; github.com/spMohanty/PlantVillage-Dataset) has several photos of many leaves.
Its ``leaf-map.json`` links photo names to leaf numbers; this script writes them as the ``group`` column of
``labels.csv``, so the crop-health page keeps every leaf on one side of each fold. Photos whose name is not in
the map (about a quarter in our check) become their own group, so some near-duplicates may remain.

Usage (PowerShell)::

    uv run python -m smartagri_core.vision.plantvillage D:\\data\\PlantVillage-Dataset --crop Tomato `
        --per-class 300 --out D:\\data\\plantvillage-tomato-300.zip
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import zipfile
from pathlib import Path

import numpy as np

IMAGE_EXT = {".jpg", ".jpeg", ".png"}


def leaf_key(filename: str) -> str:
    stem = Path(filename).stem
    return (stem.split("___", 1)[1] if "___" in stem else stem).lower()


def build(repo: Path, crop: str, per_class: int | None, out: Path, seed: int = 1) -> dict[str, object]:
    color = repo / "raw" / "color"
    if not color.is_dir():
        raise SystemExit(f"Not found: {color}. Point to the folder that contains raw/color.")
    folders = sorted(d for d in color.iterdir() if d.is_dir() and d.name.lower().startswith(crop.lower() + "___"))
    if len(folders) < 2:
        raise SystemExit(f"Found {len(folders)} class folders starting with '{crop}___' in {color}")
    leaf_map: dict[str, str] = {}
    lm = repo / "leaf-map.json"
    if lm.is_file():
        leaf_map = {k.lower(): str(v[0]) for k, v in json.loads(lm.read_text(encoding="utf-8")).items() if v}
    rng = np.random.default_rng(seed)
    rows: list[list[str]] = []
    matched = 0
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as zf:  # JPEGs are already compressed
        for folder in folders:
            label = folder.name.split("___", 1)[1]
            files = sorted(f for f in folder.iterdir() if f.suffix.lower() in IMAGE_EXT)
            if per_class and len(files) > per_class:
                files = [files[i] for i in sorted(rng.choice(len(files), per_class, replace=False))]
            for f in files:
                name = f"{label}/{f.name}"
                zf.write(f, name)
                group = leaf_map.get(leaf_key(f.name))
                matched += group is not None
                rows.append([name, label, group or name])
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(["file", "label", "group"])
        w.writerows(rows)
        zf.writestr("labels.csv", buf.getvalue())
    groups = len({r[2] for r in rows})
    return {"photos": len(rows), "classes": len(folders), "matched_to_leaves": matched, "groups": groups}


def main() -> None:  # pragma: no cover - thin command-line wrapper
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("repo", type=Path, help="Folder of the PlantVillage-Dataset copy (contains raw/color)")
    ap.add_argument("--crop", default="Tomato", help="Crop prefix of the class folders, for example Tomato or Potato")
    ap.add_argument("--per-class", type=int, default=300, help="Seeded sample of photos per class (0: all)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    info = build(a.repo, a.crop, a.per_class or None, a.out, a.seed)
    print(
        f"Wrote {a.out}: {info['photos']} photos in {info['classes']} classes, {info['groups']} groups "
        f"({info['matched_to_leaves']} photos matched to leaf numbers)."
    )


if __name__ == "__main__":  # pragma: no cover
    main()
