"""Gather the licences of what the .exe carries with it into dist, to be handed out alongside it."""
from importlib.metadata import distribution
from pathlib import Path

out = []
for name in ("pywebview", "pythonnet", "clr_loader", "bottle", "proxy_tools", "cffi", "pycparser", "typing_extensions"):
    package = distribution(name)
    texts = [f.read_text(encoding="utf-8") for f in package.files or []
             if f.name.upper().startswith(("LICENSE", "LICENCE", "COPYING"))]
    named = package.metadata.get("License-Expression") or package.metadata.get("License") or "see the project page"
    out.append(f"==== {name} {package.version} ====\n" + ("\n".join(texts) if texts else f"Licence: {named}"))
Path(__file__).with_name("dist").joinpath("Third-party licences.txt").write_text("\n\n".join(out), encoding="utf-8")
