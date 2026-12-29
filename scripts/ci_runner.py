import importlib.util
import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = ROOT / "JHS_EVENTS_SCRIPT.py"
OUT_DIR = ROOT / "output"
OUT_DIR.mkdir(parents=True, exist_ok=True)

M3U_OUT = OUT_DIR / "playlist.m3u"
JSON_OUT = OUT_DIR / "playlist.json"


def materialize_tokens() -> None:
    """Create token.txt / tokens/ from env vars if provided by GitHub Secrets."""
    token_txt = os.getenv("TOKEN_TXT", "").strip()
    if token_txt:
        (ROOT / "token.txt").write_text(token_txt + "\n", encoding="utf-8")

    tokens_dir = ROOT / "tokens"
    tokens_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("FHD_TOKEN_DIR", str(tokens_dir))
    os.environ.setdefault("SD_TOKEN_DIR", str(ROOT / "sd_tokens"))
    os.environ.setdefault("CI_ONCE", "1")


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


def find_m3u_files() -> list[Path]:
    found = []
    for base in (ROOT, OUT_DIR, ROOT / "tokens"):
        if base.exists():
            for p in base.glob("*.m3u*"):
                if p.is_file() and p.resolve() != M3U_OUT.resolve():
                    found.append(p)
    return found


def load_module_safe():
    if not SCRIPT_PATH.exists():
        raise FileNotFoundError(f"Missing {SCRIPT_PATH}")
    spec = importlib.util.spec_from_file_location("jhs_events_script", SCRIPT_PATH)
    if not spec or not spec.loader:
        raise RuntimeError("Unable to load JHS_EVENTS_SCRIPT.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["jhs_events_script"] = mod
    spec.loader.exec_module(mod)
    return mod


def try_run_generator(mod) -> None:
    """Try common entrypoints in a bounded thread so CI never hangs on loops/input."""
    candidates = [
        name for name in dir(mod)
        if any(k in name.lower() for k in ("auto_update", "export", "generate", "build_m3u", "fetch_live", "main"))
        and callable(getattr(mod, name))
    ]
    print("Discovered callables:", candidates[:12])

    for name in candidates:
        if name.startswith("_"):
            continue
        fn = getattr(mod, name)
        err = []

        def target():
            try:
                fn()
            except BaseException as e:
                err.append(e)

        t = threading.Thread(target=target, daemon=True)
        t.start()
        t.join(timeout=45)

        # Agar kisi M3U file mein channels aa gaye to ruk jao
        files = [p for p in find_m3u_files() if p.stat().st_size > 30]
        if files:
            print(f"Generator '{name}' produced M3U candidates: {[str(p) for p in files]}")
            return
        if err:
            print(f"Callable '{name}' error: {err[0]}")


def main() -> None:
    materialize_tokens()
    mod = load_module_safe()
    try_run_generator(mod)

    time.sleep(1)
    candidates = find_m3u_files()
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)

    source_text = ""
    chosen = None
    for p in candidates:
        txt = p.read_text(encoding="utf-8", errors="ignore").strip()
        if "#EXTINF" in txt or "http" in txt:
            source_text = txt
            chosen = p
            break

    if not source_text:
        print("ERROR: Koi channels nahi mile. Check karein tokens/Secrets aur JHS_EVENTS_SCRIPT.py ka fetch function.")
        sys.exit(1)

    if not source_text.startswith("#EXTM3U"):
        source_text = "#EXTM3U\n" + source_text

    M3U_OUT.write_text(source_text + "\n", encoding="utf-8")
    items = parse_m3u(source_text)

    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "source_file": chosen.name if chosen else "unknown",
        "count": len(items),
        "channels": items,
    }
    JSON_OUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"SUCCESS: {len(items)} channels written from {chosen}")


if __name__ == "__main__":
    main()
    
