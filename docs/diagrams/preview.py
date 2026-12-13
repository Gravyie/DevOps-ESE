#!/usr/bin/env python3
"""Renders each .excalidraw file to a static .svg preview (for the README and slides).
The .excalidraw files remain the editable source: open them at excalidraw.com.

    python docs/diagrams/preview.py docs/diagrams/*.excalidraw
"""
import json, sys, html
from pathlib import Path
def render(p):
    d = json.loads(Path(p).read_text()); els = d["elements"]; byid = {e["id"]: e for e in els}
    xs=[]; ys=[]
    for e in els:
        if e.get("points"):  # arrows/lines: bounds come from their points (they can point up/left)
            for px,py in e["points"]: xs.append(e["x"]+px); ys.append(e["y"]+py)
        elif e["type"] == "text" and not e.get("containerId"):
            longest = max(len(l) for l in e["text"].split("\n"))
            xs += [e["x"], e["x"] + longest * e["fontSize"] * 0.52]; ys += [e["y"], e["y"] + e["fontSize"] * 1.25]
        elif e["type"] != "text":
            xs += [e["x"], e["x"]+e.get("width",0)]; ys += [e["y"], e["y"]+e.get("height",0)]
    W, H = max(xs)+60, max(ys)+60
    o=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" font-family="Virgil, Excalifont, Comic Sans MS, Chalkboard SE, cursive"><rect width="100%" height="100%" fill="#fff"/>',
       '<defs><marker id="m" markerWidth="10" markerHeight="8" refX="9" refY="4" orient="auto"><path d="M0,0 L10,4 L0,8" fill="none" stroke="#1e1e1e"/></marker></defs>']
    for e in els:
        t=e["type"]; s=e.get("strokeColor","#1e1e1e"); f=e.get("backgroundColor","transparent"); f="none" if f=="transparent" else f
        dash=' stroke-dasharray="6 5"' if e.get("strokeStyle")=="dashed" else ""
        if t=="rectangle": o.append(f'<rect x="{e["x"]}" y="{e["y"]}" width="{e["width"]}" height="{e["height"]}" rx="10" fill="{f}" stroke="{s}" stroke-width="{e.get("strokeWidth",2)}"{dash}/>')
        elif t=="diamond":
            x,y,w,h=e["x"],e["y"],e["width"],e["height"]; o.append(f'<polygon points="{x+w/2},{y} {x+w},{y+h/2} {x+w/2},{y+h} {x},{y+h/2}" fill="{f}" stroke="{s}" stroke-width="2"/>')
        elif t in("arrow","line"):
            pts=" ".join(f'{e["x"]+a},{e["y"]+b}' for a,b in e["points"])
            mk=' marker-end="url(#m)"' if t=="arrow" else ""
            o.append(f'<polyline points="{pts}" fill="none" stroke="{s}" stroke-width="{e.get("strokeWidth",2)}"{dash}{mk}/>')
        elif t=="text":
            lines=e["text"].split("\n"); fs=e["fontSize"]; lh=fs*1.25
            c=byid.get(e.get("containerId"))
            if c and c["type"]!="arrow":
                cx=c["x"]+c["width"]/2; y0=c["y"]+c["height"]/2-lh*len(lines)/2+fs*0.9; anchor="middle"; x=cx
            elif c:  # arrow label at midpoint of polyline
                pts=c["points"]; mid=pts[len(pts)//2] if len(pts)>2 else [(pts[0][0]+pts[-1][0])/2,(pts[0][1]+pts[-1][1])/2]
                x=c["x"]+mid[0]; y0=c["y"]+mid[1]-lh*len(lines)/2+fs*0.9; anchor="middle"
                wbox=max(len(l) for l in lines)*fs*0.55; o.append(f'<rect x="{x-wbox/2}" y="{y0-fs}" width="{wbox}" height="{lh*len(lines)}" fill="#fff"/>')
            else: x=e["x"]; y0=e["y"]+fs*0.9; anchor="start"
            for i,l in enumerate(lines): o.append(f'<text x="{x}" y="{y0+i*lh}" font-size="{fs}" fill="{e.get("strokeColor","#1e1e1e")}" text-anchor="{anchor}">{html.escape(l)}</text>')
    o.append("</svg>"); out=Path(p).with_suffix(".svg"); out.write_text("\n".join(o)); return out, W, H
for p in sys.argv[1:]: print(*render(p))
