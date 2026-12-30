#!/usr/bin/env python3
"""Refresh citation counts in src/data/publications.yml from OpenAlex.

OpenAlex is a fully open catalogue of scholarly works with no API key and no
rate limit worth worrying about at this scale. Counts are written back into the
YAML at build time rather than fetched in the browser, so the published page
stays static, works without JavaScript, and does not depend on an API being up
when someone visits.

Note these counts will not match Google Scholar, which indexes a broader and
less curated set of sources and generally reports higher numbers.

Usage:
    python3 scripts/update_citations.py
    python3 scripts/update_citations.py --dry-run
    python3 scripts/update_citations.py --quiet

Exit codes:
    0  file updated, or already up to date
    1  something went wrong (network, parse, no DOIs found)

Requires no third-party packages: only the standard library.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import NoReturn

REPO = Path(__file__).resolve().parent.parent
PUBS = REPO / "src" / "data" / "publications.yml"

MAILTO = "greg.m.lucas@gmail.com"
USER_AGENT = f"greglucas.github.io (+https://greglucas.github.io; mailto:{MAILTO})"

# OpenAlex accepts up to 100 values in an OR filter; stay under it.
BATCH = 50


def die(msg: str) -> NoReturn:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


def fetch_batch(dois: list[str]) -> dict[str, int]:
    """Return {lowercased doi: citation count} for one batch of DOIs."""
    filt = "doi:" + "|".join(dois)
    params = urllib.parse.urlencode(
        {
            "filter": filt,
            "select": "doi,cited_by_count",
            "per-page": str(len(dois)),
            "mailto": MAILTO,
        }
    )
    url = f"https://api.openalex.org/works?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})

    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            payload = json.load(resp)
    except urllib.error.HTTPError as e:
        die(f"OpenAlex request failed ({e.code} {e.reason})")
    except urllib.error.URLError as e:
        die(f"could not reach OpenAlex: {e.reason}")

    counts: dict[str, int] = {}
    for work in payload.get("results", []):
        doi_url = work.get("doi") or ""
        doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi_url, flags=re.I).lower()
        if doi:
            counts[doi] = int(work.get("cited_by_count") or 0)
    return counts


CITATION_LINE = re.compile(r"^  citations(_updated)?:")
DOI_LINE = re.compile(r"^  doi:\s*(\S+)\s*$")
KEY_LINE = re.compile(r"^  ([A-Za-z_][\w-]*):")


def split_entries(lines: list[str]) -> list[list[str]]:
    """Split the file into chunks: a header chunk, then one chunk per entry.

    An entry starts at a top-level "- " line and runs until the next one, so
    every line belonging to an entry stays with it, wherever in the entry its
    fields happen to sit.
    """
    chunks: list[list[str]] = [[]]
    for line in lines:
        if line.startswith("- "):
            chunks.append([])
        chunks[-1].append(line)
    return chunks


def rewrite(
    lines: list[str], counts: dict[str, int], today: str
) -> tuple[list[str], list[tuple[str, int | None, int]]]:
    """Return the updated lines and the list of (doi, old, new) changes.

    For each entry with a DOI, every existing `citations` / `citations_updated`
    line is removed, wherever it is in the entry, and one fresh pair is written
    directly after the `doi:` line. Earlier versions only replaced citation
    lines that immediately followed `doi:`, so an entry with other fields in
    between (`featured`, `impact`) gained a second pair each run, and the
    duplicate keys made the YAML unparseable.

    If OpenAlex has no count for a DOI, the entry's existing lines are kept.
    """
    out: list[str] = []
    changes: list[tuple[str, int | None, int]] = []

    for chunk in split_entries(lines):
        doi_idx = next((k for k, l in enumerate(chunk) if DOI_LINE.match(l)), None)
        if doi_idx is None:
            out.extend(chunk)
            continue

        doi = DOI_LINE.match(chunk[doi_idx]).group(1)
        new = counts.get(doi.lower())
        if new is None:
            out.extend(chunk)
            continue

        old: int | None = None
        for line in chunk:
            cm = re.match(r"^  citations:\s*(\d+)\s*$", line)
            if cm and old is None:
                old = int(cm.group(1))

        for k, line in enumerate(chunk):
            if CITATION_LINE.match(line):
                continue
            out.append(line)
            if k == doi_idx:
                out.append(f"  citations: {new}")
                out.append(f"  citations_updated: {today}")

        if old != new:
            changes.append((doi, old, new))

    return out, changes


def duplicate_keys(lines: list[str]) -> list[str]:
    """Describe any entry that repeats a top-level key."""
    problems: list[str] = []
    for chunk in split_entries(lines)[1:]:
        title = next((l.split(":", 1)[1].strip() for l in chunk if l.startswith("  title:")), "?")
        seen: set[str] = set()
        for line in chunk:
            m = KEY_LINE.match("  " + line[2:] if line.startswith("- ") else line)
            if not m:
                continue
            if m.group(1) in seen:
                problems.append(f"{m.group(1)!r} repeated in: {title[:80]}")
            seen.add(m.group(1))
    return problems


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dry-run", action="store_true", help="report changes without writing")
    p.add_argument("--quiet", action="store_true", help="only print the summary line")
    args = p.parse_args()

    if not PUBS.exists():
        die(f"{PUBS} not found")
    text = PUBS.read_text()

    dois = re.findall(r"^  doi:\s*(\S+)\s*$", text, re.M)
    if not dois:
        die("no DOIs found in publications.yml")

    counts: dict[str, int] = {}
    for i in range(0, len(dois), BATCH):
        counts.update(fetch_batch(dois[i : i + BATCH]))

    missing = [d for d in dois if d.lower() not in counts]
    today = dt.date.today().isoformat()

    out, changes = rewrite(text.splitlines(), counts, today)

    dupes = duplicate_keys(out)
    if dupes:
        die(
            "refusing to write publications.yml: these entries would have duplicate "
            "keys, which makes the whole file unreadable and empties the publications "
            "page:\n  " + "\n  ".join(dupes)
        )

    if missing and not args.quiet:
        print(f"note: OpenAlex has no record for {len(missing)} DOI(s):", file=sys.stderr)
        for d in missing:
            print(f"  {d}", file=sys.stderr)

    if not changes:
        print(f"Citation counts already up to date ({len(counts)} works).")
        return

    if not args.quiet:
        print(f"{len(changes)} citation count(s) changed:\n")
        for doi, old, new in sorted(changes, key=lambda c: c[2] - (c[1] or 0), reverse=True):
            delta = f"+{new - old}" if old is not None else "new"
            print(f"  {doi:<44} {str(old or '-'):>5} -> {new:<5} ({delta})")
        print()

    if args.dry_run:
        print("Dry run; no changes written.")
        return

    PUBS.write_text("\n".join(out) + "\n")
    total = sum(counts.values())
    print(f"Updated {PUBS.relative_to(REPO)}: {len(counts)} works, {total} total citations.")


if __name__ == "__main__":
    main()
