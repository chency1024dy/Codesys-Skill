from __future__ import annotations

import json
from pathlib import Path


def iter_installations() -> list[dict[str, object]]:
    installations: list[dict[str, object]] = []

    hcpworks3 = Path(r"C:\Program Files\HCPWorks3_V1.3.0\CODESYS\Common\HCPWorks3.exe")
    installations.append(
        {
            "kind": "hcpworks3",
            "exe": str(hcpworks3),
            "exists": hcpworks3.exists(),
        }
    )

    patterns = (
        (Path(r"C:\Program Files"), "codesys"),
        (Path(r"C:\Program Files (x86)"), "codesys"),
    )
    seen: set[str] = {str(hcpworks3).lower()}

    for root, kind in patterns:
        if not root.exists():
            continue
        for candidate in sorted(root.glob("CODESYS*")):
            exe = candidate / "CODESYS" / "Common" / "CODESYS.exe"
            key = str(exe).lower()
            if key in seen:
                continue
            seen.add(key)
            installations.append(
                {
                    "kind": kind,
                    "exe": str(exe),
                    "exists": exe.exists(),
                }
            )

    return installations


def main() -> int:
    payload = {"installations": iter_installations()}
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
