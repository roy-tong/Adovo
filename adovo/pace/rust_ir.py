from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, Optional


OPERATIONS = {
    "review_rebalance_ir": "review-rebalance-ir",
    "review_fx_consolidation_ir": "review-fx-consolidation-ir",
    "stage_preflight_ir": "stage-preflight-ir",
    "review_ed25519_ir": "review-ed25519-ir",
}


def kernel_binary(explicit: Optional[str] = None) -> str:
    requested = explicit or os.environ.get("ADOVO_KERNEL_BINARY") or os.environ.get("OVO_KERNEL_BINARY")
    if requested:
        return str(requested)
    root = Path(__file__).resolve().parents[2]
    name = "adovo-kernel.exe" if os.name == "nt" else "adovo-kernel"
    candidates = [
        Path(__file__).resolve().parent / "_kernel" / name,
        root / "kernel-rs" / "target" / "release" / name,
        root / "kernel-rs" / "target" / "debug" / name,
    ]
    for candidate in candidates:
        if candidate.is_file() and (os.name == "nt" or os.access(str(candidate), os.X_OK)):
            return str(candidate)
    return ""


def _run_rust(operation: str, payload: Dict[str, Any], binary: str, timeout: float) -> Dict[str, Any]:
    done = subprocess.run(
        [binary, operation], input=json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        text=True, capture_output=True, timeout=timeout, check=False,
    )
    if done.returncode != 0:
        raise RuntimeError("Adovo Rust kernel failed: %s" % ((done.stderr or done.stdout).strip()))
    return json.loads(done.stdout)


def call_ir(name: str, args: tuple, kwargs: Dict[str, Any], python_fn: Callable[..., Dict[str, Any]], *,
            backend: Optional[str] = None, binary: Optional[str] = None,
            timeout: float = 30.0, allow_fallback: bool = True) -> Dict[str, Any]:
    mode = str(backend or os.environ.get("ADOVO_KERNEL_BACKEND") or os.environ.get("OVO_KERNEL_BACKEND") or "python").strip().lower()
    if mode not in ("python", "rust", "shadow"):
        raise ValueError("backend must be python, rust or shadow")
    python_result = None
    if mode in ("python", "shadow"):
        python_result = python_fn(*args, **kwargs)
    if mode == "python":
        return python_result
    candidate = kernel_binary(binary)
    if not candidate or not os.path.isfile(candidate):
        if mode == "rust" and not allow_fallback:
            raise RuntimeError("Adovo Rust kernel binary is not configured")
        return python_result if python_result is not None else python_fn(*args, **kwargs)
    payload = {"args": list(args), "kwargs": kwargs} if name == "stage_preflight_ir" else args[0]
    rust_result = _run_rust(OPERATIONS[name], payload, candidate, timeout)
    if mode == "shadow" and rust_result != python_result:
        raise RuntimeError("Adovo Rust/Python IR mismatch: %s" % name)
    return rust_result
