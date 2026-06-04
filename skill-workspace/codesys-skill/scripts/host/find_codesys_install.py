from __future__ import annotations

import json
from pathlib import Path


def append_installation(
    installations: list[dict[str, object]],
    seen: set[str],
    kind: str,
    exe: Path,
) -> None:
    key = str(exe).lower()
    if key in seen:
        return
    seen.add(key)
    installations.append(
        {
            "kind": kind,
            "exe": str(exe),
            "exists": exe.exists(),
        }
    )


def iter_installations() -> list[dict[str, object]]:
    installations: list[dict[str, object]] = []
    seen: set[str] = set()
    hcpworks3_found = False

    for root in (Path(r"C:\Program Files"), Path(r"C:\Program Files (x86)")):
        if not root.exists():
            continue
        for candidate in sorted(root.glob("HCPWorks3*")):
            hcpworks3_found = True
            append_installation(
                installations,
                seen,
                "hcpworks3",
                candidate / "CODESYS" / "Common" / "HCPWorks3.exe",
            )

    if not hcpworks3_found:
        append_installation(
            installations,
            seen,
            "hcpworks3",
            Path(r"C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe"),
        )

    patterns = (
        (Path(r"C:\Program Files"), "codesys"),
        (Path(r"C:\Program Files (x86)"), "codesys"),
    )

    for root, kind in patterns:
        if not root.exists():
            continue
        for candidate in sorted(root.glob("CODESYS*")):
            exe = candidate / "CODESYS" / "Common" / "CODESYS.exe"
            append_installation(installations, seen, kind, exe)

    return installations


def main() -> int:
    payload = {"installations": iter_installations()}
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
