#!/usr/bin/env python3
"""Pack the verified kernel binary out of a built wheel into a standalone tar.gz."""
from __future__ import annotations

import argparse
import io
import tarfile
import zipfile
from pathlib import Path


def pack_kernel_archive(wheel: Path, *, label: str, version: str, out_dir: Path) -> Path:
    with zipfile.ZipFile(wheel) as zf:
        entries = [
            n for n in zf.namelist()
            if n.startswith("adovo/pace/_kernel/adovo-kernel") and not n.endswith("/")
        ]
        if len(entries) != 1:
            raise ValueError("expected one kernel binary in wheel, found %s" % entries)
        data = zf.read(entries[0])
    is_win = label.startswith("windows") or wheel.name.endswith("_win_amd64.whl")
    arcname = "adovo-kernel.exe" if is_win else "adovo-kernel"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / ("adovo-kernel-%s-%s.tar.gz" % (version, label))
    info = tarfile.TarInfo(name=arcname)
    info.size = len(data)
    info.mode = 0o755
    info.mtime = 0
    with tarfile.open(out, "w:gz") as tf:
        tf.addfile(info, io.BytesIO(data))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--out-dir", default="wheel-out")
    args = parser.parse_args()
    out = pack_kernel_archive(
        Path(args.wheel), label=args.label, version=args.version, out_dir=Path(args.out_dir)
    )
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
