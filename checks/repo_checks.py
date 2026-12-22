#!/usr/bin/env python3
"""Repository checks shared by all jbogaert-labs projects.

    repo_checks.py language [--text-dir DIR] [--locale GLOB ...]
    repo_checks.py links [--external]
    repo_checks.py names

Run it from the root of a checkout. Only the standard library is used.
Exit codes: 0 = clean, 1 = findings, 2 = the check itself could not run.

Exceptions, one Python regular expression per line, matched against "path:line:text"
(blank lines and lines starting with # are ignored):
    language  .language-allow
    links     .links-allow
    names     .release-allow
"""
import argparse
import concurrent.futures
import fnmatch
import html
import json
import os
import pathlib
import re
import subprocess
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

# Common Dutch words. Two different ones in a text make it Dutch.
DUTCH = set("""
aan aangemaakt aantal achter afgelopen alle alleen altijd andere bekijk bent beschikbaar bestaat bestanden
bij bijgewerkt daarna dan dat de deze die dit doet door dus een eerst eerste eigen elk elke er even geen
geleden gebruik gebruikt gevonden geweest gewijzigd hebben heeft het hier hoe hoeveel iets ingesteld jouw
kan kies kunnen laatste maar maak meer met minder moet moeten naar niet niets nieuw nieuwe nodig nog nooit
nu omdat onder ook opnieuw over sinds staan staat te tijdens toestel toestellen tot tussen uit uur van
vanaf veel verbinding volgende voor vorige waar waarom wanneer wat weinig welke werd werkt wordt worden
zelf zich zie zijn zit zoals zodat zonder
""".split())
# Of those, spelled like an English word: these never count.
DUTCH -= set("die door even dan over".split())
# Words that only occur in Dutch interfaces. One is enough, so short labels are found too.
STRONG = set("""
aanmaken aanmelden aanpassen afmelden annuleren bestand bestanden beheer beveiliging bewaren bijwerken
downloaden gebruiker gebruikers gebruikersnaam geheugen gelukt herstarten herstellen inloggen inschakelen
installeren instellingen meldingen mislukt onbekend opslaan opslag overzicht schijf sluiten toepassen
toevoegen uitgeschakeld uitloggen uitschakelen verbinden verversen vernieuwen verwijderd verwijderen
voltooid volgende vorige wachtwoord wijzigen wijzigingen zoeken
""".split())
WORD = re.compile(r"[^\W\d_]+(?:['-][^\W\d_]+)*")
# Not language: placeholders, code, and tokens such as SOME_SETTING, path/to/file, name.ext or .hidden.
CODE = re.compile(r"\{[^{}]*\}|<code>.*?</code>|<[^<>]+>|`[^`]*`|\S*(?:[_/\\]|\w\.\w)\S*|(?<!\S)\.\w+")

# English is the default language of these files. A page.md with a page.nl.md next to it counts as well.
ENGLISH_DOCS = ("README.md", "CHANGELOG.md", "SECURITY.md", "CONTRIBUTING.md", "CODE_OF_CONDUCT.md",
                "docs/index.md", "docs/install.md", "profile/README.md")
LOCALES = ("*/en.json", "*/en/*.json", "*.en.json", "*.en.ts", "*/en.ts", "*/en/*.ts", "*/_locales/en/messages.json")

PRIVATE_IP = (r"(?<![\d.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}(?![\d.]*\d)")
WHOLE_RANGE = re.compile(r"\b(?:10\.0\.0\.0/8|172\.16\.0\.0/12|192\.168\.0\.0/16)\b")


def tracked():
    out = subprocess.run(["git", "ls-files", "-z"], check=True, capture_output=True).stdout
    return [p for p in out.decode("utf-8", "surrogateescape").split("\0") if p and os.path.isfile(p)]


def read(path):
    data = pathlib.Path(path).read_bytes()
    return None if b"\0" in data[:8192] else data.decode("utf-8", "replace")


def allow_list(name):
    rules = []
    if os.path.isfile(name):
        for number, line in enumerate(pathlib.Path(name).read_text(encoding="utf-8").splitlines(), 1):
            if line.strip() and not line.lstrip().startswith("#"):
                try:
                    rules.append(re.compile(line))
                except re.error as error:
                    sys.exit(fail(f"{name}:{number}: invalid regular expression: {error}"))
    return rules


def fail(message):
    print(f"::error::{message}")
    return 2


def report(title, findings, allow, hidden=False):
    """Print findings (path, line, text). With hidden=True the text stays out of the public log."""
    rules = allow_list(allow)
    left = [f for f in dict.fromkeys(findings) if not any(r.search(f"{f[0]}:{f[1]}:{f[2]}") for r in rules)]
    for path, line, text in left[:200]:
        print(f"{path}:{line}" + ("" if hidden else f": {text.strip()[:200]}"))
    if len(left) > 200:
        print(f"... and {len(left) - 200} more")
    if left:
        print(f"::error::{title}: {len(left)} finding(s). Fix them, or add a narrow exception to {allow}.")
        return 1
    print(f"{title}: clean")
    return 0


# --- language -----------------------------------------------------------------------------------------------

def is_dutch(text):
    words = {w.lower() for w in WORD.findall(CODE.sub(" ", text))}
    return bool(words & STRONG) or len(words & DUTCH) >= 2


def json_strings(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if not key.startswith("_"):  # notes for translators
                yield from json_strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from json_strings(value)
    elif isinstance(node, str):
        yield node


def locale_texts(path, source):
    """English texts of a locale file with their line. Keys may be Dutch source texts, so only values count."""
    if path.endswith(".json"):
        lines = source.splitlines()
        for text in json_strings(json.loads(source)):
            needle = json.dumps(text, ensure_ascii=False)
            line = next((n for n, l in enumerate(lines, 1) if l.rstrip().rstrip(",").endswith(needle)), 1)
            yield line, text
    else:
        for number, line in enumerate(source.splitlines(), 1):
            if line.lstrip().startswith(("//", "*", "/*")):
                continue
            value = re.sub(r"""^\s*(?:[\w$]+|"[^"]*"|'[^']*')\s*:""", "", line)
            for match in re.finditer(r'"((?:[^"\\]|\\.)*)"|\'((?:[^\'\\]|\\.)*)\'|`([^`]*)`', value):
                yield number, next(g for g in match.groups() if g is not None)


def prose(source):
    """Markdown lines without code, link targets, HTML and the Dutch parts of a bilingual page."""
    fence, dutch = None, False
    for number, line in enumerate(source.splitlines(), 1):
        mark = re.match(r"\s*(`{3,}|~{3,})", line)
        if mark:
            fence = None if fence and mark[1].startswith(fence) else fence or mark[1]
            continue
        if fence:
            continue
        # A Dutch part announces itself: a heading (up to the next heading of that level) a flag or a bold "Nederlands:".
        head = re.match(r"(#+)\s", line)
        if head and (not dutch or dutch is True or len(head[1]) <= dutch):
            dutch = len(head[1]) if re.search(r"Nederlands|🇳🇱", line) else False
        elif "🇳🇱" in line or re.match(r"[*_]*Nederlands\b", line):
            dutch = dutch or True
        elif dutch is True and not line.strip():
            dutch = False
        if dutch:
            continue
        line = re.sub(r"\[[^\]]*\]\([^)]*\.nl\.md[^)]*\)", " ", line)
        line = re.sub(r"`[^`]*`|\]\([^)]*\)|<[^>]+>|https?://\S+", " ", line)
        yield number, line


def check_language(args):
    files, findings, seen = tracked(), [], 0
    patterns = args.locale or LOCALES
    for path in files:
        if not any(fnmatch.fnmatch("/" + path, "*/" + p.lstrip("*/")) or fnmatch.fnmatch(path, p) for p in patterns):
            continue
        if "node_modules/" in path or not path.endswith((".json", ".ts")):
            continue
        source = read(path)
        try:
            texts = list(locale_texts(path, source))
        except ValueError as error:
            return fail(f"{path}: not valid JSON: {error}")
        seen += len(texts)
        findings += [(path, line, text) for line, text in texts if is_dutch(text)]
    names = set(files)
    for path in files:
        if path in ENGLISH_DOCS or (path.endswith(".md") and path[:-3] + ".nl.md" in names):
            for line, text in prose(read(path) or ""):
                seen += 1
                if is_dutch(text):
                    findings.append((path, line, text))
    if args.text_dir:
        pages = sorted(p for p in pathlib.Path(args.text_dir).rglob("*.txt") if p.is_file())
        if not pages:
            return fail(f"no .txt files in {args.text_dir}: the screens were not captured")
        for page in pages:
            name = str(page.relative_to(args.text_dir))
            for number, line in enumerate(page.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                seen += 1
                if is_dutch(line):
                    findings.append((name, number, line))
    if not seen:
        return fail("no English texts found: pass the locale files with --locale")
    print(f"{seen} English texts checked")
    return report("Dutch text in the English version", findings, ".language-allow")


# --- links --------------------------------------------------------------------------------------------------

def slug(title):
    """Anchors as GitHub makes them."""
    title = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", re.sub(r"<[^>]+>", "", title)).replace("`", "")
    title = "".join(c for c in title.strip().lower() if c in " -_" or unicodedata.category(c)[0] in "LNM")
    return title.replace(" ", "-")


def anchors(path, cache={}):
    if path not in cache:
        found, fence = set(), None
        for line in (read(path) or "").splitlines():
            mark = re.match(r"\s*(`{3,}|~{3,})", line)
            if mark:
                fence = None if fence and mark[1].startswith(fence) else fence or mark[1]
                continue
            if fence:
                continue
            found |= set(re.findall(r"""(?:id|name)=["']([^"']+)["']""", line))
            head = re.match(r"\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$", line)
            if head:
                custom = re.search(r"\{[^}]*#([\w-]+)[^}]*\}\s*$", head[1])
                base = custom[1] if custom else slug(head[1])
                name, count = base, 1
                while name in found:
                    name, count = f"{base}-{count}", count + 1
                # MkDocs folds accents and repeated dashes, GitHub does not. Accept both.
                plain = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode()
                found |= {name, re.sub(r"-+", "-", plain).strip("-")}
        cache[path] = found
    return cache[path]


def link_targets(source):
    fence = None
    for number, line in enumerate(source.splitlines(), 1):
        mark = re.match(r"\s*(`{3,}|~{3,})", line)
        if mark:
            fence = None if fence and mark[1].startswith(fence) else fence or mark[1]
            continue
        if fence:
            continue
        line = re.sub(r"(`+).+?\1", "", line)
        for match in re.finditer(r"""\]\(\s*<?([^)\s>]+)>?(?:\s+["'][^)]*)?\)|(?:href|src)=["']([^"']+)["']|"""
                                 r"""^\s{0,3}\[[^\]^]+\]:\s*<?(\S+?)>?(?:\s|$)|<(https?://[^>\s]+)>""", line):
            yield number, html.unescape(next(g for g in match.groups() if g))


def fetch(url):
    """None when the link works or cannot be judged, otherwise the reason. Only a clear 'gone' is an error."""
    request = urllib.request.Request(url, headers={"User-Agent": "repo-checks"})
    for _ in range(2):
        try:
            with urllib.request.urlopen(request, timeout=20):
                return None
        except urllib.error.HTTPError as error:
            if error.code in (404, 410):
                return f"HTTP {error.code}"
            return None
        except (OSError, ValueError):
            continue
    print(f"::warning::could not check {url}")
    return None


def check_links(args):
    findings, external, checked = [], {}, 0
    root = pathlib.Path.cwd().resolve()
    for path in tracked():
        page = path.endswith(".md") or (path.endswith(".html") and "/" not in path)
        if not page or "node_modules/" in path or "/vendor/" in path:
            continue
        source = read(path)
        if source is None:
            continue
        for line, target in link_targets(source):
            if re.search(r"[{}$]|<|\bexample\.(com|org|net)\b|//(localhost|127\.0\.0\.1)", target):
                continue
            if target.startswith(("http://", "https://")):
                external.setdefault(target.split("#")[0], []).append((path, line, target))
                continue
            if re.match(r"[a-z][\w+.-]*:|//|/", target, re.I):
                continue
            checked += 1
            name, _, anchor = target.partition("#")
            name = urllib.parse.unquote(name.split("?")[0])
            file = (root / path).parent / name if name else root / path
            file = pathlib.Path(os.path.normpath(file))
            if not file.exists():
                findings.append((path, line, f"{target} (file not found)"))
            elif anchor and file.suffix == ".md":
                # On the docs site a Dutch page links to page.md and lands on page.nl.md.
                dutch = file.with_suffix(".nl.md")
                known = anchors(str(file)) | (anchors(str(dutch)) if path.endswith(".nl.md") and dutch.exists() else set())
                if urllib.parse.unquote(anchor) not in known:
                    findings.append((path, line, f"{target} (heading not found)"))
    print(f"{checked} links inside the repository checked")
    if args.external:
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            for url, reason in zip(external, pool.map(fetch, external)):
                if reason:
                    findings += [(p, n, f"{t} ({reason})") for p, n, t in external[url]]
        print(f"{len(external)} external links checked")
    return report("Dead links", findings, ".links-allow")


# --- names --------------------------------------------------------------------------------------------------

def check_names(_args):
    own = [l.strip() for l in os.environ.get("OWN_NAMES", "").splitlines() if l.strip()]
    if not own:
        print("::warning::OWN_NAMES is not set (normal for a pull request from a fork): only private addresses are checked")
    try:
        names = re.compile("|".join(f"(?:{p})" for p in own), re.I) if own else None
    except re.error:
        return fail("OWN_NAMES contains an invalid regular expression")
    address, findings = re.compile(PRIVATE_IP), []
    for path in tracked():
        if path in (".release-allow", ".language-allow", ".links-allow"):
            continue
        source = read(path)
        for number, line in enumerate((source or "").splitlines(), 1):
            if address.search(WHOLE_RANGE.sub("", line)) or (names and names.search(line)):
                findings.append((path, number, line))
        if names and names.search(path):
            findings.append((path, 0, path))
    return report("Own names or private addresses", findings, ".release-allow", hidden=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="check", required=True)
    language = sub.add_parser("language")
    language.add_argument("--text-dir", help="folder with the visible text of each English screen, one .txt per screen")
    language.add_argument("--locale", action="append", help="glob of English locale files (repeatable)")
    language.set_defaults(run=check_language)
    links = sub.add_parser("links")
    links.add_argument("--external", action="store_true", help="also request links to other sites")
    links.set_defaults(run=check_links)
    sub.add_parser("names").set_defaults(run=check_names)
    args = parser.parse_args()
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
