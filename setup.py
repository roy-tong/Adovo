from pathlib import Path
import platform
import os
import shutil
import subprocess

from setuptools import Distribution, setup
from setuptools.command.build_py import build_py
from setuptools.command.bdist_wheel import bdist_wheel

ROOT = Path(__file__).resolve().parent
CRATE = ROOT / "kernel-rs"


def binary_name():
    return "adovo-kernel.exe" if os.name == "nt" else "adovo-kernel"


def kernel_binary_path(crate_dir=CRATE, env=None):
    env = os.environ if env is None else env
    target_base = Path(env.get("CARGO_TARGET_DIR") or (Path(crate_dir) / "target"))
    target_triple = (env.get("CARGO_BUILD_TARGET") or "").strip()
    exe = "adovo-kernel.exe" if (target_triple.endswith("windows-msvc") or (not target_triple and os.name == "nt")) else "adovo-kernel"
    if target_triple:
        return target_base / target_triple / "release" / exe
    return target_base / "release" / exe


def rust_available(env=None):
    env = os.environ if env is None else env
    return (
        env.get("ADOVO_SKIP_RUST_BUILD") != "1"
        and (CRATE / "Cargo.toml").is_file()
        and bool(shutil.which("cargo") or env.get("CARGO"))
    )


class PACEBuildPy(build_py):
    def run(self):
        super().run()
        destination_dir = Path(self.build_lib) / "adovo" / "pace" / "_kernel"
        self.distribution._binary_built = False
        if not rust_available():
            shutil.rmtree(destination_dir, ignore_errors=True)
            return
        cargo = os.environ.get("CARGO") or shutil.which("cargo")
        subprocess.run([cargo, "build", "--release", "--manifest-path", str(CRATE / "Cargo.toml")], check=True)
        source = kernel_binary_path()
        destination_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination_dir / binary_name())
        self.distribution._binary_built = True


class PaceWheel(bdist_wheel):
    def get_tag(self):
        plat = super().get_tag()[2]
        if plat.startswith("macosx") and plat.endswith("_universal2"):
            arch = "arm64" if platform.machine() == "arm64" else "x86_64"
            plat = plat[:-len("universal2")] + arch
        if plat.startswith("macosx") and plat.endswith("_arm64"):
            parts = plat.split("_")
            if len(parts) >= 3 and int(parts[1]) < 11:
                parts[1] = "11"
            plat = "_".join(parts)
        if os.environ.get("ADOVO_SKIP_RUST_BUILD") == "1":
            return ("py3", "none", "any")
        plat = os.environ.get("ADOVO_WHEEL_PLATFORM") or plat
        return ("py3", "none", plat)


class PACEDistribution(Distribution):
    def has_ext_modules(self):
        return rust_available()


setup(cmdclass={"build_py": PACEBuildPy, "bdist_wheel": PaceWheel}, distclass=PACEDistribution)
