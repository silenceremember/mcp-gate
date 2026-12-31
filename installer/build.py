"""Build a single offline Windows x64 installer with the .NET Framework compiler."""

import hashlib
import os
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
version = "3.14.11"
archive = f"python-{version}-embed-amd64.zip"
sha256 = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
output = root / "dist"
output.mkdir(exist_ok=True)
runtime = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else output / archive
if len(sys.argv) == 1 and not runtime.exists():
    with urllib.request.urlopen(
        f"https://www.python.org/ftp/python/{version}/{archive}", timeout=90
    ) as response:
        runtime.write_bytes(response.read())
if hashlib.sha256(runtime.read_bytes()).hexdigest() != sha256:
    sys.exit(f"Unexpected checksum for {archive}")
compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
with tempfile.TemporaryDirectory() as tmp:
    bundle = Path(tmp) / "gate.zip"
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as z:
        for file in (
            "auto.py",
            "manage.py",
            "gate.py",
            "host.py",
            "settings.json",
            "mcp-gate.cmd",
            "README.md",
            "installer/configure.py",
        ):
            z.write(root / file, Path(file).name)
    subprocess.run(
        [
            str(compiler),
            "/nologo",
            "/target:winexe",
            "/platform:x64",
            "/optimize+",
            "/reference:System.IO.Compression.dll",
            "/reference:System.Windows.Forms.dll",
            f"/resource:{runtime},python.zip",
            f"/resource:{bundle},gate.zip",
            f"/out:{output / 'MCP-Gate-Setup.exe'}",
            str(root / "installer/Setup.cs"),
        ],
        check=True,
    )
print(output / "MCP-Gate-Setup.exe")
