#!/usr/bin/env python3
"""Local helper for the lab-log skill. Standard library only; no network access.

  lab_log.py setup <sheet link or ID> --me <name> --email <address>
                                                    save settings on this computer
  lab_log.py email <address>                        add or change the email only
  lab_log.py config                                 show settings
  lab_log.py snapshot [--allow-fewer]               save the sheet as CSV

The connector's results are only visible to Claude, so `snapshot` copies the last
get_values results out of the Claude Code transcript; nothing is retyped.
Settings and snapshots live in ~/.madlab-lab-log, outside this repository.
"""
import argparse, csv, json, re, sys, time
from datetime import datetime
from pathlib import Path

HOME = Path.home() / ".madlab-lab-log"
CONFIG = HOME / "config.json"
OUT = HOME / "snapshots"


def load():
    if not CONFIG.exists():
        sys.exit("NOT SET UP: run  lab_log.py setup <sheet link> --me <name>")
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def save(cfg):
    HOME.mkdir(mode=0o700, exist_ok=True)
    CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    print("saved", CONFIG)


def valid_email(s):
    s = s.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", s):
        raise argparse.ArgumentTypeError("not an email address")
    return s


def setup(a):
    m = re.search(r"/spreadsheets/d/([\w-]+)", a.sheet)
    sheet = m.group(1) if m else a.sheet.strip()
    if not re.fullmatch(r"[\w-]{30,}", sheet):
        sys.exit("That is not a Google Sheets link or ID")
    save({"spreadsheet_id": sheet, "me": a.me, "email": a.email})


def read_tabs(sheet, max_age):
    """Newest full read (starting at A1) of each tab, from recent transcripts."""
    cutoff = time.time() - max_age * 60
    root = Path.home() / ".claude" / "projects"
    found = {}
    for path in root.glob("*/*.jsonl"):
        if path.stat().st_mtime < cutoff:
            continue
        calls = set()
        with open(path, encoding="utf-8") as f:
            for line in f:
                if "get_values" not in line and "tool_result" not in line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                content = (d.get("message") or {}).get("content")
                for b in content if isinstance(content, list) else []:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "tool_use" and b["name"].endswith("get_values"):
                        if b["input"].get("spreadsheetId") == sheet:
                            calls.add(b["id"])
                    elif b.get("type") == "tool_result" and b.get("tool_use_id") in calls:
                        t = b.get("content") or ""
                        if not isinstance(t, str):
                            t = "".join(x.get("text", "") for x in t)
                        try:
                            r = json.loads(t)
                            tab, _, cells = r["range"].partition("!")
                            when = datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).timestamp()
                        except (ValueError, KeyError, TypeError):
                            continue
                        tab = tab.strip("'")
                        if cells.startswith("A1:") and when >= cutoff and when > found.get(tab, (0,))[0]:
                            found[tab] = (when, r.get("values", []))
    return {tab: rows for tab, (_, rows) in found.items()}


def snapshot(a):
    tabs = read_tabs(load()["spreadsheet_id"], a.max_age)
    if not tabs.get("Log"):
        sys.exit(f"No read of Log!A1:J2000 in the last {a.max_age} minutes; read it again first")
    old = OUT / "latest_Log.csv"
    if old.exists() and not a.allow_fewer:
        with open(old, encoding="utf-8-sig", newline="") as f:
            n = sum(1 for _ in csv.reader(f))
        if len(tabs["Log"]) < n:
            sys.exit(f"STOP: Log now has {len(tabs['Log'])} rows, last snapshot has {n}. "
                     "Rows may have been deleted; nothing saved.")
    OUT.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d_%H%M%S")
    for tab, rows in tabs.items():
        safe = re.sub(r'[\\/:*?"<>|]', "_", tab)
        width = max(map(len, rows), default=0)
        for name in (f"{stamp}_{safe}.csv", f"latest_{safe}.csv"):
            with open(OUT / name, "w", encoding="utf-8-sig", newline="") as f:
                csv.writer(f).writerows(r + [""] * (width - len(r)) for r in rows)
        print(tab, len(rows), "rows")
    print("saved in", OUT)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup")
    s.add_argument("sheet")
    s.add_argument("--me", required=True)
    s.add_argument("--email", required=True, type=valid_email)
    s = sub.add_parser("email")
    s.add_argument("email", type=valid_email)
    sub.add_parser("config")
    s = sub.add_parser("snapshot")
    s.add_argument("--allow-fewer", action="store_true")
    s.add_argument("--max-age", type=float, default=15, help="minutes")
    a = p.parse_args()
    if a.cmd == "setup":
        setup(a)
    elif a.cmd == "email":
        save({**load(), "email": a.email})
    elif a.cmd == "config":
        print(json.dumps(load(), ensure_ascii=False, indent=2))
    else:
        snapshot(a)


if __name__ == "__main__":
    main()
