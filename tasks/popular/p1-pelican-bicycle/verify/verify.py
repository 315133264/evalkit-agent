#!/usr/bin/env python3
"""Validate a single-file SVG deliverable and collect media metadata."""
from __future__ import annotations
import argparse, json
from pathlib import Path
import xml.etree.ElementTree as ET

SHAPE_TAGS = {"path","rect","circle","ellipse","line","polyline","polygon","text","g","use"}

def local(tag: str) -> str:
    return tag.rsplit("}",1)[-1].lower()

def main() -> int:
    p=argparse.ArgumentParser()
    p.add_argument("--workspace",required=True)
    p.add_argument("--output",required=True)
    p.add_argument("--file",required=True)
    p.add_argument("--min-elements",type=int,default=8)
    a=p.parse_args()
    ws=Path(a.workspace); out=Path(a.output); out.parent.mkdir(parents=True,exist_ok=True)
    target=ws/a.file
    checks=[]; metrics={"file":a.file,"elements":0,"viewBox":None}
    def add(cid, ok, notes="", evidence=None):
        checks.append({"id":cid,"passed":bool(ok),"notes":"" if ok else notes,"evidence":evidence or ""})
    exists=target.is_file()
    add("file_ok",exists,"SVG file is missing",str(target))
    root=None
    if exists:
        try:
            root=ET.parse(target).getroot()
        except Exception as exc:
            add("valid_svg",False,f"invalid XML: {exc}",str(target))
        else:
            tag=local(root.tag)
            add("valid_svg",tag=="svg",f"root element is {tag}, expected svg",tag)
            vb=(root.attrib.get("viewBox") or "").replace(","," ").split()
            ok_vb=False
            try:
                vals=[float(x) for x in vb]
                ok_vb=len(vals)==4 and vals[2]>0 and vals[3]>0
            except Exception:
                pass
            metrics["viewBox"]=root.attrib.get("viewBox")
            add("viewbox",ok_vb,"viewBox must be four positive numbers",metrics["viewBox"])
            elements=sum(1 for e in root.iter() if local(e.tag) in SHAPE_TAGS)
            metrics["elements"]=elements
            add("elements",elements>=a.min_elements,f"expected at least {a.min_elements} drawing elements, got {elements}",elements)
            external=[]
            for e in root.iter():
                tag=local(e.tag)
                if tag=="script": external.append("script")
                if tag=="image":
                    href=e.attrib.get("href") or e.attrib.get("{http://www.w3.org/1999/xlink}href") or ""
                    if href and not href.startswith("data:"): external.append("image:"+href[:80])
            add("no_external",not external,"external/script references are not allowed",external)
    result={"checks":checks,"metrics":metrics,"media":{"format":"svg","file":a.file,**metrics}}
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return 0

if __name__=="__main__":
    raise SystemExit(main())
