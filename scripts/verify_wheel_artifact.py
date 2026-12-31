#!/usr/bin/env python3
"""Verify `adovo` wheel platform tag, bundled kernel arch and binary execution."""
from __future__ import annotations

import argparse
import json
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

X86_64_PLATFORMS = {"win_amd64", "manylinux_2_28_x86_64", "musllinux_1_2_x86_64", "macosx_10_13_x86_64"}
ARM64_PLATFORMS = {"manylinux_2_28_aarch64", "musllinux_1_2_aarch64", "macosx_11_0_arm64"}


def expected_arch_family(platform_tag: str) -> str:
    if platform_tag in ("py3-none-any", "any"):
        return "pure"
    if platform_tag in X86_64_PLATFORMS:
        return "x86_64"
    if platform_tag in ARM64_PLATFORMS:
        return "arm64"
    raise ValueError("unsupported platform tag: %s" % platform_tag)


def binary_arch_family(data: bytes) -> str:
    if data[:4] == b"\x7fELF":
        endian = "<" if data[5] == 1 else ">"
        machine = struct.unpack_from(endian + "H", data, 18)[0]
        if machine == 62:
            return "x86_64"
        if machine == 183:
            return "arm64"
        raise ValueError("unexpected ELF machine: %d" % machine)
    if data[:4] in (b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf"):
        endian = "<" if data[:4] == b"\xcf\xfa\xed\xfe" else ">"
        cputype = struct.unpack_from(endian + "I", data, 4)[0]
        if cputype == 0x01000007:
            return "x86_64"
        if cputype == 0x0100000C:
            return "arm64"
        raise ValueError("unexpected Mach-O cputype: %x" % cputype)
    if data[:2] == b"MZ":
        pe_off = struct.unpack_from("<I", data, 0x3C)[0]
        machine = struct.unpack_from("<H", data, pe_off + 4)[0]
        if machine == 0x8664:
            return "x86_64"
        raise ValueError("unexpected PE machine: %x" % machine)
    raise ValueError("unknown binary format")


def verify_wheel(wheel: Path, *, expect_platform: str, run_binary: bool = False) -> dict:
    family = expected_arch_family(expect_platform)
    if family == "pure":
        if not wheel.name.endswith("-py3-none-any.whl"):
            raise ValueError("expected py3-none-any wheel, got %s" % wheel.name)
        with zipfile.ZipFile(wheel) as zf:
            if any(n.startswith("adovo/pace/_kernel/") for n in zf.namelist()):
                raise ValueError("pure fallback wheel must not contain kernel binary")
        return {"wheel": wheel.name, "platform": expect_platform, "binary_arch": None, "ran": False}

    if not wheel.name.endswith("-py3-none-%s.whl" % expect_platform):
        raise ValueError("wheel %s does not match tag %s (linux_x86_64 tags are forbidden)" % (wheel.name, expect_platform))

    with zipfile.ZipFile(wheel) as zf:
        names = zf.namelist()
        kernels = [n for n in names if n.startswith("adovo/pace/_kernel/adovo-kernel") and not n.endswith("/")]
        if len(kernels) != 1:
            raise ValueError("expected one bundled adovo-kernel binary, found %s" % kernels)
        payload = zf.read(kernels[0])

    arch = binary_arch_family(payload)
    if arch != family:
        raise ValueError("binary arch %s != wheel family %s" % (arch, family))

    if run_binary:
        suffix = ".exe" if expect_platform.startswith("win_") else ""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / ("adovo-kernel" + suffix)
            exe.write_bytes(payload)
            exe.chmod(0o755)
            proc = subprocess.run([str(exe), "--version"], capture_output=True, text=True, timeout=30)
            if proc.returncode != 0 or not proc.stdout.strip():
                raise ValueError("bundled adovo-kernel failed --version: rc=%s stderr=%s" % (proc.returncode, proc.stderr))
    return {"wheel": wheel.name, "platform": expect_platform, "binary_arch": arch, "ran": run_binary}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel")
    parser.add_argument("--expect-platform", required=True)
    parser.add_argument("--run-binary", action="store_true")
    args = parser.parse_args(argv)
    try:
        info = verify_wheel(Path(args.wheel), expect_platform=args.expect_platform, run_binary=args.run_binary)
    except (ValueError, OSError, zipfile.BadZipFile, subprocess.SubprocessError) as exc:
        print("WHEEL_VERIFY_FAIL: %s" % exc, file=sys.stderr)
        return 1
    print(json.dumps(info, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
