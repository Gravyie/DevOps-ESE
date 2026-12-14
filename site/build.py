#!/usr/bin/env python3
"""Build the website: the landing page (site/index.html) plus every Markdown file in docs/.

    python site/build.py            # writes _site/   (open _site/index.html, or serve it)

The docs are the same Markdown files people read on GitHub. Links between .md files are
rewritten to .html, so both places work. Needs: pip install markdown
"""
from __future__ import annotations

import html
import re
import shutil
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parents[1]
DOCS, OUT = ROOT / "docs", ROOT / "_site"
REPO = "https://github.com/Gravyie/DevOps-ESE"

NAV = [
    ("Start", [("getting-started", "Getting started"), ("how-it-works", "How it works"), ("commands", "Commands")]),
    ("Use", [("rules", "Rules"), ("safety", "Safety"), ("troubleshooting", "Troubleshooting")]),
    ("Inside", [("architecture", "Architecture"), ("cost", "Cost"), ("evidence/live-run-2026-12-14", "Live-run evidence")]),
    ("Decisions", [("adr/0001-event-driven-drift-detection", "0001 Events + full check"), ("adr/0002-single-writer", "0002 One writer per resource"),
                   ("adr/0003-terraform-local-state", "0003 Local Terraform state"), ("adr/0004-targeted-revert", "0004 Targeted fixes"),
                   ("adr/0005-local-console", "0005 Local web view"), ("adr/0006-cli-and-watch-tag", "0006 CLI + watch tag")]),
    ("Course", [("uc10", "For reviewers (UC10)"), ("demo-script", "Demo script")]),
]

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · plumb docs</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Faculty+Glyphic&family=IBM+Plex+Mono:wght@400;500&family=Inter:wght@400;500;600&display=swap" rel="stylesheet">
<link rel="stylesheet" href="{root}assets/site.css">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath d='M12 0v6' stroke='%2314110F' stroke-width='2'/%3E%3Crect x='8' y='6' width='8' height='3' rx='1' fill='%2314110F'/%3E%3Cpath d='M7 10h10l-5 13z' fill='%23FF4D00'/%3E%3C/svg%3E">
</head><body>
<header class="nav"><div class="nav-in">
<a class="brand" href="{root}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 0v6" stroke="#14110F" stroke-width="1.6"/><rect x="8" y="6" width="8" height="3" rx="1" fill="#14110F"/><path d="M7 10h10l-5 13z" fill="#FF4D00"/></svg><span>plumb</span></a>
<nav class="nav-links"><a href="{root}">Home</a><a class="on" href="{root}docs/getting-started.html">Docs</a><a href="{repo}">GitHub ↗</a></nav>
</div></header>
<div class="docs"><aside class="side">{side}</aside>
<article class="prose">{body}
<p class="edit">This page is <a href="{repo}/blob/main/docs/{src}">docs/{src}</a> in the repository.</p></article></div>
</body></html>"""


def rel_root(page: str) -> str:
    """'adr/0001-x' -> '../../' (from _site/docs/adr/ back to _site/)."""
    return "../" * (page.count("/") + 1)


def side(current: str) -> str:
    up = "../" * current.count("/")
    out = []
    for group, items in NAV:
        out.append(f"<h4>{group}</h4>")
        for slug, label in items:
            cls = ' class="on"' if slug == current else ""
            out.append(f'<a{cls} href="{up}{slug}.html">{html.escape(label)}</a>')
    return "".join(out)


def fix_links(body: str, page: str) -> str:
    # docs/x.md -> x.html; leave external links and anchors alone
    body = re.sub(r'href="(?!https?:|#|mailto:)([^"]+?)\.md(#[^"]*)?"', lambda m: f'href="{m.group(1)}.html{m.group(2) or ""}"', body)
    # links that leave docs/ (../src/..., ../README) point at GitHub
    depth = page.count("/")
    body = re.sub(r'href="((?:\.\./){%d,})([^"]+)"' % (depth + 1),
                  lambda m: f'href="{REPO}/blob/main/{m.group(2)}"', body)
    # a bare diagrams/ folder link -> GitHub tree
    body = body.replace('href="diagrams/"', f'href="{REPO}/tree/main/docs/diagrams"')
    return body


def build() -> list[str]:
    shutil.rmtree(OUT, ignore_errors=True)
    (OUT / "assets").mkdir(parents=True)
    shutil.copy2(ROOT / "site" / "index.html", OUT / "index.html")
    for f in (ROOT / "site" / "assets").iterdir():
        shutil.copy2(f, OUT / "assets" / f.name)
    shutil.copytree(DOCS / "diagrams", OUT / "docs" / "diagrams", ignore=shutil.ignore_patterns("*.py", "__pycache__"))
    (OUT / "docs" / "evidence").mkdir(parents=True, exist_ok=True)
    for img in (DOCS / "evidence").glob("*.png"):
        shutil.copy2(img, OUT / "docs" / "evidence" / img.name)

    built = []
    for md in sorted(DOCS.rglob("*.md")):
        page = md.relative_to(DOCS).with_suffix("").as_posix()
        text = md.read_text()
        title = next((ln[2:].strip() for ln in text.splitlines() if ln.startswith("# ")), page)
        body = markdown.markdown(text, extensions=["tables", "fenced_code", "toc", "sane_lists"])
        out = OUT / "docs" / f"{page}.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(PAGE.format(title=html.escape(re.sub(r"[`*]", "", title)), root=rel_root(page), side=side(page),
                                   body=fix_links(body, page), repo=REPO, src=md.relative_to(DOCS).as_posix()))
        built.append(page)
    # /docs/ opens Getting started
    (OUT / "docs" / "index.html").write_text(
        '<!DOCTYPE html><meta charset="utf-8"><meta http-equiv="refresh" content="0; url=getting-started.html">'
        '<link rel="canonical" href="getting-started.html"><a href="getting-started.html">Getting started</a>')
    (OUT / ".nojekyll").write_text("")
    return built


def broken_links() -> list[str]:
    """Every local href/src in the built site must point at a file that exists."""
    bad = []
    for f in OUT.rglob("*.html"):
        for url in re.findall(r'(?:href|src)="([^"]+)"', f.read_text()):
            if re.match(r"(https?:|data:|mailto:|#)", url):
                continue
            target = (f.parent / url.split("#")[0]).resolve()
            if url.endswith("/"):
                target = target / "index.html"
            if not target.exists():
                bad.append(f"{f.relative_to(OUT)} -> {url}")
    return bad


if __name__ == "__main__":
    pages = build()
    missing = [s for _, items in NAV for s, _ in items if s not in pages]
    if missing:
        raise SystemExit(f"nav points at pages that do not exist: {missing}")
    if bad := broken_links():
        raise SystemExit("broken links:\n  " + "\n  ".join(bad))
    print(f"built {len(pages)} pages into {OUT.relative_to(ROOT)}/, no broken links")
