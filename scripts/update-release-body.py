#!/usr/bin/env python3
"""Insert or replace the build-sources block in a GitHub release body."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

START_MARKER = "<!-- proot-static:sources:start -->"
END_MARKER = "<!-- proot-static:sources:end -->"

ASSET_ORDER = (
    "proot-x86_64-static",
    "proot-aarch64-static",
    "proot-riscv64-static",
)
REQUIRED_KEYS = ("asset", "repo", "ref", "commit")

UPSTREAM_REPO = "https://github.com/proot-me/proot"
RISCV_FORK_REPO = "https://github.com/Jer6y/proot"
RISCV_PR_URL = "https://github.com/proot-me/proot/pull/375"


class SourcesError(ValueError):
    """Raised when SOURCES metadata is malformed."""


def parse_sources(text: str) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    current: dict[str, str] = {}

    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            if current:
                entries.append(current)
                current = {}
            continue
        if line.startswith("#"):
            continue
        if "=" not in line:
            raise SourcesError(f"line {lineno}: expected key=value")
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key or not value:
            raise SourcesError(f"line {lineno}: empty key or value")
        if key in current:
            raise SourcesError(f"line {lineno}: duplicate key {key!r} in block")
        current[key] = value

    if current:
        entries.append(current)
    if not entries:
        raise SourcesError("SOURCES is empty")

    by_asset: dict[str, dict[str, str]] = {}
    for entry in entries:
        missing = [key for key in REQUIRED_KEYS if key not in entry]
        if missing:
            raise SourcesError(
                "block missing required keys: " + ", ".join(missing)
            )
        asset = entry["asset"]
        if asset in by_asset:
            raise SourcesError(f"duplicate asset: {asset}")
        if not re.fullmatch(r"[0-9a-f]{7,40}", entry["commit"]):
            raise SourcesError(f"invalid commit for {asset}: {entry['commit']}")
        by_asset[asset] = entry

    missing_assets = [asset for asset in ASSET_ORDER if asset not in by_asset]
    extra_assets = sorted(set(by_asset) - set(ASSET_ORDER))
    if missing_assets or extra_assets:
        raise SourcesError(
            "unexpected asset set: "
            f"missing={missing_assets}, unexpected={extra_assets}"
        )

    return [by_asset[asset] for asset in ASSET_ORDER]


def parse_repo(repo: str) -> tuple[str, str, str]:
    parsed = urlparse(repo)
    path = parsed.path.strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    parts = path.split("/")
    if (
        parsed.scheme not in ("http", "https")
        or parsed.netloc != "github.com"
        or len(parts) != 2
        or not all(parts)
    ):
        raise SourcesError(f"unsupported repository URL: {repo}")
    owner, name = parts
    return owner, name, f"https://github.com/{owner}/{name}"


def asset_phrase(assets: list[str]) -> tuple[str, str]:
    quoted = [f"`{asset}`" for asset in assets]
    if len(quoted) == 1:
        return quoted[0], "is"
    if len(quoted) == 2:
        return f"{quoted[0]} and {quoted[1]}", "are"
    return ", ".join(quoted[:-1]) + f", and {quoted[-1]}", "are"


def render_section(entries: list[dict[str, str]]) -> str:
    rows: list[str] = []
    upstream_entries: list[dict[str, str]] = []
    fork_entries: list[dict[str, str]] = []

    for entry in entries:
        owner, name, repo_url = parse_repo(entry["repo"])
        label = f"{owner}/{name}"
        commit = entry["commit"]
        commit_url = f"{repo_url}/commit/{commit}"
        if re.fullmatch(r"[0-9a-fA-F]{40}", entry["ref"]):
            ref = entry["ref"][:8] + "…"
        else:
            ref = entry["ref"]

        rows.append(
            f"| `{entry['asset']}` | [{label}]({repo_url}) | "
            f"`{ref}` | [`{commit[:8]}`]({commit_url}) |"
        )

        if repo_url == UPSTREAM_REPO:
            upstream_entries.append(entry)
        else:
            fork_entries.append(entry)

    paragraphs: list[str] = []

    if upstream_entries:
        asset_text, verb = asset_phrase(
            [entry["asset"] for entry in upstream_entries]
        )
        refs = {entry["ref"] for entry in upstream_entries}
        if len(refs) != 1:
            raise SourcesError(
                "upstream entries must share one ref: " + ", ".join(sorted(refs))
            )
        ref = next(iter(refs))
        paragraphs.append(
            f"{asset_text} {verb} built from upstream "
            f"[proot-me/proot]({UPSTREAM_REPO}) at `{ref}`."
        )

    for entry in fork_entries:
        owner, name, repo_url = parse_repo(entry["repo"])
        label = f"{owner}/{name}"
        asset_text, verb = asset_phrase([entry["asset"]])
        text = (
            f"{asset_text} {verb} built from the community "
            f"[{label}]({repo_url}) fork at pinned commit "
            f"`{entry['commit']}`, not from upstream."
        )
        if repo_url == RISCV_FORK_REPO:
            text += (
                " That fork is based on an older PRoot revision; upstream "
                f"riscv64 support is tracked in [PR #375]({RISCV_PR_URL}). "
                "The intent is to switch riscv64 to upstream once that port "
                "merges."
            )
        if entry.get("patches"):
            text += (
                f" The build applies `{entry['patches']}` to the fork source."
            )
        paragraphs.append(text)

    paragraphs.append(
        "Full metadata, including compiler versions, is recorded in the "
        "attached `SOURCES` file."
    )

    lines = [
        START_MARKER,
        "### Build sources",
        "",
        "| Asset | Source | Ref | Commit |",
        "|---|---|---|---|",
        *rows,
    ]
    for paragraph in paragraphs:
        lines.extend(["", paragraph])
    lines.append(END_MARKER)
    return "\n".join(lines)


def update_body(body: str, entries: list[dict[str, str]]) -> str:
    block = render_section(entries)
    start_count = body.count(START_MARKER)
    end_count = body.count(END_MARKER)

    if start_count == 0 and end_count == 0:
        if body.strip() == "":
            return block + "\n"
        if body.endswith("\n\n"):
            separator = ""
        elif body.endswith("\n"):
            separator = "\n"
        else:
            separator = "\n\n"
        return body + separator + block + "\n"

    if start_count != 1 or end_count != 1:
        raise ValueError(
            "release body must contain exactly one start and one end marker"
        )

    start = body.index(START_MARKER)
    end = body.index(END_MARKER)
    if end < start:
        raise ValueError("release body end marker appears before start marker")

    return body[:start] + block + body[end + len(END_MARKER) :]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument(
        "--body",
        type=Path,
        help="current release body file (default: read from stdin)",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)

    try:
        entries = parse_sources(args.sources.read_text(encoding="utf-8"))
        if args.body is not None:
            body = args.body.read_text(encoding="utf-8")
        else:
            body = sys.stdin.read()
        updated = update_body(body, entries)
        args.output.write_text(updated, encoding="utf-8")
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
