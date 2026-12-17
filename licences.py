"""Gather the licences of what the .exe carries with it into dist, to be handed out alongside it."""
from importlib.metadata import distribution
from pathlib import Path

# pywebview carries Microsoft's WebView2 DLLs but not their notice; from nuget.org/packages/Microsoft.Web.WebView2
WEBVIEW2 = """==== Microsoft WebView2 SDK ====
Copyright (C) Microsoft Corporation. All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are
met:

   * Redistributions of source code must retain the above copyright
notice, this list of conditions and the following disclaimer.
   * Redistributions in binary form must reproduce the above
copyright notice, this list of conditions and the following disclaimer
in the documentation and/or other materials provided with the
distribution.
   * The name of Microsoft Corporation, or the names of its contributors
may not be used to endorse or promote products derived from this
software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
"AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
"""

out = []
for name in ("pywebview", "pythonnet", "clr_loader", "bottle", "proxy_tools", "cffi", "pycparser", "typing_extensions"):
    package = distribution(name)
    texts = [f.read_text(encoding="utf-8") for f in package.files or []
             if f.name.upper().startswith(("LICENSE", "LICENCE", "COPYING"))]
    named = package.metadata.get("License-Expression") or package.metadata.get("License") or "see the project page"
    out.append(f"==== {name} {package.version} ====\n" + ("\n".join(texts) if texts else f"Licence: {named}"))
out.append(WEBVIEW2)
Path(__file__).with_name("dist").joinpath("Third-party licences.txt").write_text("\n\n".join(out), encoding="utf-8")
