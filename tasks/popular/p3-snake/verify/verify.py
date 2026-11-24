#!/usr/bin/env python3
"""Structural checks for the popular Snake game task."""
from __future__ import annotations
import argparse, json, re
from pathlib import Path

def main() -> int:
    p=argparse.ArgumentParser(); p.add_argument("--workspace",required=True); p.add_argument("--output",required=True); a=p.parse_args()
    ws=Path(a.workspace); out=Path(a.output); out.parent.mkdir(parents=True,exist_ok=True)
    target=ws/"index.html"; text=target.read_text(encoding="utf-8",errors="replace") if target.is_file() else ""
    low=text.lower()
    checks=[]
    def add(cid, ok, note=""):
        checks.append({"id":cid,"passed":bool(ok),"notes":"" if ok else note,"evidence":""})
    add("file_ok", target.is_file(), "index.html is missing")
    add("html", bool(re.search(r"<html|<body", low)), "no html/body")
    add("canvas_or_board", bool(re.search(r"<canvas|id=[\"']?(game|board|grid)", low)), "no canvas or board")
    add("no_external", not re.search(r"<script[^>]+src=|<link[^>]+href=[\"']https?", low), "external script/style reference")
    add("keyboard", bool(re.search(r"keydown|onkeydown|keyup|arrow", low)), "no keyboard handling")
    add("score", bool(re.search(r"score|得分|分数", low)), "no score display")
    add("restart", bool(re.search(r"restart|重新开始|重开|reset", low)), "no restart control")
    result={"checks":checks,"metrics":{"bytes":len(text),"has_canvas":bool(re.search(r"<canvas",low))},"media":{"format":"html"}}
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return 0

if __name__=="__main__": raise SystemExit(main())
