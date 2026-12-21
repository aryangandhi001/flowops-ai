"""Render Mermaid diagram sources (*.mmd) to SVG and PNG with a headless Chromium browser.

    python scripts/handbook/render_mermaid.py docs/handbook/diagrams

For every ``X.mmd`` whose ``X.svg`` is missing or older, writes ``X.svg`` (vector, used in the
PDF and on GitHub) and ``X.png`` (2x raster, used in the DOCX, because Word does not render the
HTML labels Mermaid places inside SVG ``<foreignObject>`` elements).

Mermaid itself is a pinned local copy (``$FLOWOPS_STORE/cache/mermaid/mermaid.min.js``, version
in ``MERMAID_VERSION``), so builds work offline and are reproducible.
"""

import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MERMAID_VERSION = "11.4.1"
MERMAID_JS = Path(os.environ.get("FLOWOPS_STORE", "/mnt/d/flowops-ai-store")) / "cache" / \
    "mermaid" / "mermaid.min.js"
CONFIG = {"startOnLoad": False, "theme": "neutral", "securityLevel": "strict",
          "fontFamily": "DejaVu Sans, Arial, sans-serif",
          "flowchart": {"htmlLabels": True, "curve": "basis"},
          "sequence": {"useMaxWidth": False}, "er": {"useMaxWidth": False},
          "state": {"useMaxWidth": False}}


def browser() -> str:
    # FLOWOPS_BROWSER overrides the search (CI: the runner's /usr/bin/chromium is a snap wrapper
    # that aborts when headless, so CI points this at google-chrome).
    if chosen := os.environ.get("FLOWOPS_BROWSER"):
        return chosen
    for candidate in ("brave-browser", "chromium", "chromium-browser", "google-chrome"):
        if path := shutil.which(candidate):
            return path
    sys.exit("No Chromium-family browser found")


def _stale(sources: list[Path]) -> list[Path]:
    return [s for s in sources
            if not s.with_suffix(".svg").exists()
            or s.with_suffix(".svg").stat().st_mtime < s.stat().st_mtime]


def render_svgs(sources: list[Path]) -> None:
    """Render all stale sources in ONE browser launch (much faster than one launch each)."""
    if not MERMAID_JS.exists():
        sys.exit(f"Mermaid not found at {MERMAID_JS}; download mermaid@{MERMAID_VERSION} "
                 "dist/mermaid.min.js from jsDelivr into that path")
    blocks = [{"id": f"d{i}", "code": s.read_text(encoding="utf-8")} for i, s in enumerate(sources)]
    page = f"""<!doctype html><html><head><meta charset="utf-8">
<script src="{MERMAID_JS.as_uri()}"></script></head><body><pre id="out"></pre><script>
mermaid.initialize({json.dumps(CONFIG)});
(async () => {{
  const blocks = {json.dumps(blocks)};
  const results = {{}};
  for (const b of blocks) {{
    try {{ results[b.id] = {{svg: (await mermaid.render(b.id, b.code)).svg}}; }}
    catch (e) {{ results[b.id] = {{error: String(e && e.message || e)}}; }}
  }}
  document.getElementById("out").textContent = JSON.stringify(results);
  document.title = "done";
}})();
</script></body></html>"""
    with tempfile.TemporaryDirectory() as tmp:
        page_path = Path(tmp) / "render.html"
        page_path.write_text(page, encoding="utf-8")
        dom = subprocess.run(  # nosec B603 # the found browser on a page written above
            [browser(), "--headless", "--disable-gpu", "--allow-file-access-from-files",
             "--virtual-time-budget=60000", "--dump-dom", page_path.as_uri()],
            check=True, capture_output=True, text=True, timeout=300).stdout
    match = re.search(r'<pre id="out">(.*?)</pre>', dom, re.DOTALL)
    if not match or not match.group(1).strip():
        sys.exit("Mermaid rendering produced no output (script error or timeout)")
    results = json.loads(html.unescape(match.group(1)))
    failed = []
    for i, source in enumerate(sources):
        result = results[f"d{i}"]
        if "error" in result:
            failed.append(f"{source.name}: {result['error'].splitlines()[0]}")
            continue
        # Mermaid writes HTML void tags (<br>) inside labels. Inline that is fine, but an SVG
        # loaded as an image must be strict XML, or the PDF shows a broken image.
        svg = re.sub(r"<(br|hr|img)((?:\s[^<>]*?)?)\s*(?<!/)>", r"<\1\2/>", result["svg"])
        source.with_suffix(".svg").write_text(svg, encoding="utf-8")
        print(f"  rendered {source.with_suffix('.svg').name}")
    if failed:
        sys.exit("Mermaid syntax errors:\n  " + "\n  ".join(failed))


def rasterize(svgs: list[Path]) -> None:
    exe = browser()
    for svg in svgs:
        png = svg.with_suffix(".png")
        if png.exists() and png.stat().st_mtime >= svg.stat().st_mtime:
            continue
        box = re.search(r'viewBox="[\d.\-]+ [\d.\-]+ ([\d.]+) ([\d.]+)"', svg.read_text())
        if not box:
            print(f"  WARNING: no viewBox in {svg.name}; PNG skipped")
            continue
        width, height = (int(float(v)) + 2 for v in box.groups())
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "shot.html"
            page.write_text(f'<html><body style="margin:0;background:#fff">'
                            f'<img src="{svg.as_uri()}" width="{width}" height="{height}">'
                            f"</body></html>")
            subprocess.run(  # nosec B603 # the found browser on a page written above
                [exe, "--headless", "--disable-gpu", "--hide-scrollbars",
                 "--allow-file-access-from-files", "--force-device-scale-factor=2",
                 f"--window-size={width},{height}", f"--screenshot={png}", page.as_uri()],
                check=True, capture_output=True, timeout=120)


def render_directory(directory: Path) -> None:
    sources = sorted(directory.glob("*.mmd"))
    stale = _stale(sources)
    if stale:
        render_svgs(stale)
    rasterize(sorted(directory.glob("*.svg")))


if __name__ == "__main__":
    for arg in sys.argv[1:] or ["docs/handbook/diagrams"]:
        render_directory(Path(arg))
