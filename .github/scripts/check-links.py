#!/usr/bin/env python3
"""Checks what the pages need from inside this repository: run by CI on every pull request.

Usage: python3 .github/scripts/check-links.py [path to the repository]

It reads files only and uses the standard library. It checks that every page parses with
its elements properly closed and every ID used once, that every relative link, image,
script, style and font exists, that every #fragment has a target on its page, that each
section ID a store listing links to is on its policy and the root page forwards it, and
that README.md has 15 lines at most. The full page check, scripts/check-pages.py in the
tools-privacy-policy skill, still runs before a push.
"""
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()

# Section IDs that store listings link to, and the earlier IDs they still use (the table
# under "Links that must not break" in the tools-privacy-policy skill).
LISTED = {
    "chrome-extensions/index.html": [
        "call-light", "default-zoom", "dns-organizer", "glyph-richard", "googliam-chatner",
        "later-gator", "otp-smartfill", "rene-discards", "time-loop-extension",
        "otp-smart-fill", "renee-discards", "elgato-meet-light", "simply-dns-organizer",
    ],
    "workspace-add-ons/index.html": [
        "bloodgethound", "loopy", "peazysign", "scheduler", "whizard", "time-loop",
        "gws-whizard", "adobe-wan-kenobi", "shared-terms-terms-of-use",
    ],
}
# Lists in the root page's <head> script that forward /#<id> to the policy that has it.
FORWARDS = {
    "extensions": "chrome-extensions/index.html",
    "renamed": "chrome-extensions/index.html",
    "addOns": "workspace-add-ons/index.html",
    "mergedAddOns": "workspace-add-ons/index.html",
}

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
        "source", "track", "wbr"}
# Elements whose end tag HTML lets a page leave out.
OPTIONAL_END = {"html", "head", "body", "p", "li", "dt", "dd", "option", "optgroup",
                "tr", "td", "th", "thead", "tbody", "tfoot", "colgroup", "caption", "rt", "rp"}
FOREIGN = {"svg", "math"}

failures = []


def fail(where, message):
    failures.append(f"{where}: {message}")


class Page(HTMLParser):
    """Collects IDs and references and reports elements that are not closed properly."""

    def __init__(self, name):
        super().__init__(convert_charrefs=True)
        self.name = name
        self.stack = []
        self.ids = []
        self.refs = []
        self.scripts = []
        self.in_script = False

    def where(self):
        return f"{self.name}:{self.getpos()[0]}"

    def open_tag(self, tag, attrs, closes):
        names = [n for n, _ in attrs]
        twice = sorted({n for n in names if names.count(n) > 1})
        if twice:
            fail(self.where(), f"<{tag}> repeats the attribute {', '.join(twice)}")
        values = dict(attrs)
        if values.get("id") is not None:
            self.ids.append(values["id"])
        for attr in ("href", "src"):
            if values.get(attr):
                self.refs.append((self.getpos()[0], values[attr]))
        if values.get("srcset"):
            for item in values["srcset"].split(","):
                if item.strip():
                    self.refs.append((self.getpos()[0], item.split()[0]))
        foreign = any(t in FOREIGN for t in self.stack) or tag in FOREIGN
        if not closes and tag not in VOID:
            self.stack.append(tag)
        elif closes and tag not in VOID and not foreign:
            fail(self.where(), f"<{tag}/> is not a void element and stays open in HTML")
        self.in_script = tag == "script" and not closes

    def handle_starttag(self, tag, attrs):
        self.open_tag(tag, attrs, False)

    def handle_startendtag(self, tag, attrs):
        self.open_tag(tag, attrs, True)

    def handle_endtag(self, tag):
        self.in_script = False
        if tag in VOID:
            return
        if tag not in self.stack:
            fail(self.where(), f"</{tag}> closes an element that is not open")
            return
        while self.stack:
            top = self.stack.pop()
            if top == tag:
                return
            if top not in OPTIONAL_END:
                fail(self.where(), f"</{tag}> comes before <{top}> is closed")

    def handle_data(self, data):
        if self.in_script:
            self.scripts.append(data)

    def close(self):
        super().close()
        left = [t for t in self.stack if t not in OPTIONAL_END]
        if left:
            fail(self.name, "elements never closed: " + ", ".join(left))


def local(ref):
    """The path and fragment of a reference inside the site, or None for other hosts."""
    parts = urlsplit(ref)
    if parts.scheme or parts.netloc or ref.startswith("//"):
        return None
    return unquote(parts.path), unquote(parts.fragment)


def resolve(base, path):
    target = (base.parent / path) if path else base
    if path.endswith("/") or target.is_dir():
        target = target / "index.html"
    return target.resolve()


pages = {}
for file in sorted(ROOT.rglob("*.html")):
    if file.relative_to(ROOT).parts[0].startswith("."):
        continue
    name = file.relative_to(ROOT).as_posix()
    text = file.read_text(encoding="utf-8")
    if not text.lstrip().lower().startswith("<!doctype html>"):
        fail(name, "does not start with <!doctype html>")
    page = Page(name)
    page.feed(text)
    page.close()
    pages[name] = page
    twice = sorted({i for i in page.ids if page.ids.count(i) > 1})
    if twice:
        fail(name, "IDs used more than once: " + ", ".join(twice))

if not pages:
    fail(str(ROOT), "no HTML pages found")


def ids_of(file):
    page = pages.get(file.relative_to(ROOT).as_posix())
    return set(page.ids) if page else set()


for name, page in pages.items():
    base = ROOT / name
    for line, ref in page.refs:
        found = local(ref)
        if found is None:
            continue
        path, fragment = found
        target = resolve(base, path)
        if not target.is_relative_to(ROOT):
            fail(f"{name}:{line}", f"{ref} points outside the repository")
            continue
        if not target.exists():
            fail(f"{name}:{line}", f"{ref} does not exist")
            continue
        # "#top" is the top of any page, by the HTML standard.
        if fragment and fragment != "top" and target.suffix == ".html" and fragment not in ids_of(target):
            fail(f"{name}:{line}", f"{ref} has no element with the ID {fragment}")

for css in sorted(ROOT.rglob("*.css")):
    if css.relative_to(ROOT).parts[0].startswith("."):
        continue
    name = css.relative_to(ROOT).as_posix()
    for match in re.finditer(r"""url\(\s*(['"]?)([^'")]+)\1\s*\)""", css.read_text(encoding="utf-8")):
        found = local(match.group(2))
        if found is None or match.group(2).startswith("data:"):
            continue
        if not resolve(css, found[0]).exists():
            fail(name, f"url({match.group(2)}) does not exist")

for file, listed in LISTED.items():
    have = set(pages[file].ids) if file in pages else set()
    absent = [i for i in listed if i not in have]
    if absent:
        fail(file, "missing section IDs that store listings link to: " + ", ".join(absent))

root = pages.get("index.html")
script = "\n".join(root.scripts) if root else ""
for var, file in FORWARDS.items():
    match = re.search(r"var " + var + r" = \[([^\]]*)\];", script)
    if not match:
        fail("index.html", f"the <head> script has no list {var}")
        continue
    have = set(pages[file].ids) if file in pages else set()
    lost = [i for i in re.findall(r'"([^"]+)"', match.group(1)) if i not in have]
    if lost:
        fail("index.html", f"{var} forwards IDs that {file} does not have: " + ", ".join(lost))
forwarded = set()
for var in FORWARDS:
    match = re.search(r"var " + var + r" = \[([^\]]*)\];", script)
    if match:
        forwarded.update(re.findall(r'"([^"]+)"', match.group(1)))
unforwarded = [i for f in LISTED for i in LISTED[f] if i != "shared-terms-terms-of-use" and i not in forwarded]
if unforwarded:
    fail("index.html", "does not forward the listed section IDs " + ", ".join(unforwarded))

readme = ROOT / "README.md"
lines = len(readme.read_text(encoding="utf-8").splitlines()) if readme.exists() else 0
if lines > 15:
    fail("README.md", f"has {lines} lines; it stays at 15 at most")

print(f"Checked {len(pages)} pages, {sum(len(p.refs) for p in pages.values())} links and references.")
if failures:
    print("\n".join("FAIL " + f for f in failures))
    sys.exit(1)
print("All checks passed.")
