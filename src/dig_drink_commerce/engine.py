"""Select the local engine once. A missing or mismatched binary never changes the data format."""

import os

VERSION = "0.12.0"
mode = os.getenv("DDC_ENGINE", "auto").lower()
if mode not in {"auto", "rust", "python"}:
    raise RuntimeError("DDC_ENGINE must be auto, rust or python")
core = None
if mode != "python":
    try:
        import ddc_native

        if getattr(ddc_native, "__version__", None) != VERSION:
            raise ImportError("Rust wheel version mismatch")
        core = ddc_native
    except (ImportError, OSError) as exc:
        if mode == "rust":
            raise RuntimeError("Build the matching Rust module with python native/build.py") from exc


def backend():
    return "Rust" if core is not None else "Python"
