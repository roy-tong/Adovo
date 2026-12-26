from pathlib import Path
import platform
import os
import shutil
import subprocess

from setuptools import Distribution, setup
from setuptools.command.build_py import build_py
from setuptools.command.bdist_wheel import bdist_wheel

ROOT = Path(__file__).resolve().parent


class PACEBuildPy(build_py):
    def run(self):
        super().run()
        binary_name = "adovo-kernel.exe" if os.name == "nt" else "adovo-kernel"
        target_dir = ROOT / "kernel-rs" / "target" / "release"
        destination_dir = Path(self.build_lib) / "adovo" / "pace" / "_kernel"
        cargo = shutil.which("cargo")
        skip = os.environ.get("ADOVO_SKIP_RUST_BUILD") == "1"
        if skip or cargo is None:
            return
        subprocess.run([cargo, "build", "--release", "--manifest-path", str(ROOT / "kernel-rs" / "Cargo.toml")], check=True)
        source = target_dir / binary_name
        if source.is_file():
            destination_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination_dir / binary_name)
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
        plat = os.environ.get("ADOVO_WHEEL_PLATFORM") or plat
        return ("py3", "none", plat)


class PACEDistribution(Distribution):
    def has_ext_modules(self):
        return os.environ.get("ADOVO_SKIP_RUST_BUILD") != "1" and shutil.which("cargo") is not None


setup(cmdclass={"build_py": PACEBuildPy, "bdist_wheel": PaceWheel}, distclass=PACEDistribution)
