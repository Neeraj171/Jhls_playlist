import importlib.util
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = ROOT / "JHS_EVENTS_SCRIPT.py"
OUT_DIR = ROOT / "output"
OUT_DIR.mkdir(parents=True, exist_ok=True)

M3U_OUT = OUT_DIR / "playlist.m3u"
JSON_OUT = OUT_DIR / "playlist.json"


def parse_m3u(text: str) -> list[dict]:
    items = []
    current = None

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            title = line.split(",", 1)[1].strip() if "," in line else "Stream"

            def attr(name: str) -> str:
                m = re.search(rf'{name}="([^"]*)"', line)
                return m.group(1) if m else ""

            current = {
                "name": title,
                "tvg_id": attr("tvg-id"),
                "tvg_logo": attr("tvg-logo"),
                "group": attr("group-title") or "Live",
                "url": "",
            }
        elif not line.startswith("#") and current is not None:
            current["url"] = line
            items.append(current)
            current = None

    return items


def load_module_safe():
    if not SCRIPT_PATH.exists():
        return None
    spec = importlib.util.spec_from_file_location("jhs_events_script", SCRIPT_PATH)
    if not spec or not spec.loader:
        return None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["jhs_events_script"] = mod
    spec.loader.exec_module(mod)
    return mod


def main() -> None:
    os.environ.setdefault("FHD_TOKEN_DIR", str(ROOT / "tokens"))
    os.environ.setdefault("SD_TOKEN_DIR", str(ROOT / "sd_tokens"))
    os.environ.setdefault("CI_ONCE", "1")

    mod = load_module_safe()
    for fn_name in ("export_once", "run_once", "generate_once"):
        fn = getattr(mod, fn_name, None) if mod else None
        if callable(fn):
            fn()
            break

    candidates = [
        ROOT / "fhd_auto.m3u",
        ROOT / getattr(mod, "M3U_FILENAME", "fhd_auto.m3u") if mod else ROOT / "fhd_auto.m3u",
        M3U_OUT,
    ]
    source_text = "#EXTM3U\n"
    for cand in candidates:
        if cand.exists() and cand.stat().st_size > 0:
            source_text = cand.read_text(encoding="utf-8", errors="ignore")
            break

    if not source_text.lstrip().startswith("#EXTM3U"):
        source_text = "#EXTM3U\n" + source_text.lstrip()

    M3U_OUT.write_text(source_text.rstrip() + "\n", encoding="utf-8")

    items = parse_m3u(source_text)
    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(items),
        "channels": items,
    }
    JSON_OUT.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"OK: {len(items)} channels -> {M3U_OUT} & {JSON_OUT}")


if __name__ == "__main__":
    main()
  
