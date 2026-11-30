#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Check that canonical numbers appear consistently across reports and docs."""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, encoding="utf-8-sig")


def git_show(root: Path, ref: str, rel: str) -> str:
    """File content at a git ref (rel is relative to root, which is inside the repo)."""
    import subprocess

    top = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True, check=True).stdout.strip()
    repo_rel = (root / rel).resolve().relative_to(Path(top).resolve()).as_posix()
    out = subprocess.run(["git", "-C", top, "show", f"{ref}:{repo_rel}"],
                         capture_output=True, check=True)
    return out.stdout.decode("utf-8-sig")


def resolve_value(root: Path, source: dict, ref: str | None = None) -> Any:
    """Value of a fact now (ref=None) or at a git ref (for stale detection)."""
    if "literal" in source:
        return source["literal"]
    path = root / source["file"]
    if ref is None and not path.exists():
        raise FileNotFoundError(path)
    if "path" in source:
        value: Any = json.loads(git_show(root, ref, source["file"])) if ref else read_json(path)
        for part in str(source["path"]).split("."):
            if isinstance(value, list):
                value = value[int(part)]
            else:
                value = value[part]
        return value
    if "csv" in source or "column" in source:
        if ref:
            import io

            df = pd.read_csv(io.StringIO(git_show(root, ref, source["file"])))
        else:
            df = read_csv(path)
        where = source.get("where") or {}
        for col, expected in where.items():
            df = df[df[col].astype(str) == str(expected)]
        if df.empty:
            raise KeyError(f"no CSV row matches {where!r} in {path}")
        return df.iloc[0][source["column"]]
    raise KeyError(f"source has no path/csv/column/literal: {source!r}")


def format_variants(value: Any, kind: str, decimals: int, overrides: list[str] | None) -> list[str]:
    if overrides:
        return [str(v) for v in overrides]
    if kind == "int":
        n = int(round(float(value)))
        return [str(n), f"{n:,}", f"{n:,}".replace(",", " ")]
    if kind == "float":
        v = float(value)
        out = []
        for d in sorted({decimals, min(decimals + 1, 6)}):
            dot = f"{v:.{d}f}"
            out.extend([dot, dot.replace(".", ",")])
        return list(dict.fromkeys(out))
    return [str(value)]


def clean_html(text: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return html.unescape(text)


def notebook_text(text: str) -> str:
    try:
        nb = json.loads(text)
    except json.JSONDecodeError:
        return text
    parts = []
    for cell in nb.get("cells", []):
        parts.append("".join(cell.get("source", [])))
        for output in cell.get("outputs", []):
            if "text" in output:
                parts.append("".join(output["text"]))
            data = output.get("data") or {}
            for key in ("text/plain", "text/html"):
                if key in data:
                    parts.append("".join(data[key]))
    return "\n".join(parts)


def artifact_texts(root: Path, rel: str) -> str:
    path = root / rel
    # non-breaking / thin spaces in "4 082" behave like ordinary spaces
    raw = re.sub("[  ]", " ", path.read_text(encoding="utf-8", errors="replace"))
    suffix = path.suffix.lower()
    if suffix in {".html", ".htm"}:
        # Do not scan raw HTML: embedded base64 images contain arbitrary
        # digits that look like stale numbers.
        return re.sub(r"\s+", " ", clean_html(raw))
    if suffix == ".ipynb":
        # Same for notebook outputs with base64 PNG payloads.
        return notebook_text(raw)
    return raw


def numeric_boundary_pattern(value: str) -> str:
    escaped = re.escape(value)
    return rf"(?<![\d.,]){escaped}(?![\d])"


def normalise(value: str) -> str:
    return re.sub(r"[\s\u00a0]+", "", value).strip(".,;:").lower()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, type=Path)
    ap.add_argument("--config", required=True, type=Path)
    ap.add_argument("--out", type=Path, default=Path("review"))
    ap.add_argument("--warn-only", action="store_true")
    args = ap.parse_args()

    config = read_json(args.config)
    root = args.root
    errors = 0
    warnings = 0
    fact_results = []
    stale_hits = []
    guarded_results = []
    artifacts = set()

    for fact in config.get("facts", []):
        fid = fact.get("id") or fact.get("source", {}).get("path", "fact")
        required = fact.get("required_in") or []
        if isinstance(required, str):
            required = [required]
        try:
            value = resolve_value(root, fact["source"])
            variants = format_variants(value, fact.get("kind", "float"), int(fact.get("decimals", 3)), fact.get("variants"))
        except Exception as exc:  # noqa: BLE001 - report the actual source problem
            fact_results.append({
                "id": fid,
                "status": "error",
                "expected": None,
                "variants": [],
                "found_in": [],
                "missing_in": required,
                "gap": [f"source error: {exc}"],
            })
            errors += 1
            continue
        found_in, missing_in = [], []
        for rel in required:
            artifacts.add(rel)
            path = root / rel
            if not path.exists():
                missing_in.append(rel)
                continue
            text = artifact_texts(root, rel)
            # numeric boundaries: 0.654 must not be "found" inside 0.6541,
            # nor 4082 inside 40820
            if any(re.search(numeric_boundary_pattern(v), text) for v in variants):
                found_in.append(rel)
            else:
                missing_in.append(rel)
        status = "ok" if not missing_in else "error"
        if status == "error":
            errors += 1
        fact_results.append({
            "id": fid,
            "status": status,
            "expected": value,
            "variants": variants,
            "found_in": found_in,
            "missing_in": missing_in,
            "gap": [] if status == "ok" else [f"missing in {missing_in}"],
        })

    derived = []
    stale_from = config.get("stale_from")
    if stale_from:
        ref = stale_from["git_ref"]
        wanted = stale_from.get("facts", "all")
        severity = stale_from.get("severity", "warning")
        for fact in config.get("facts", []):
            fid = fact.get("id")
            if wanted != "all" and fid not in wanted:
                continue
            if "literal" in fact.get("source", {}):
                continue
            if not fact.get("context"):
                # a bare old number (0.667, 1.090) recurs by coincidence; without the
                # fact's own label next to it a hit would be noise
                derived.append({"fact": fid, "status": "skipped", "reason": "fact has no context regex"})
                continue
            kind, dec = fact.get("kind", "float"), int(fact.get("decimals", 3))
            try:
                old = resolve_value(root, fact["source"], ref)
                new = resolve_value(root, fact["source"])
            except Exception as exc:  # noqa: BLE001 - fact absent at that ref
                derived.append({"fact": fid, "status": "skipped", "reason": f"not resolvable at {ref}: {exc}"})
                continue
            old_v = format_variants(old, kind, dec, None)
            new_v = set(format_variants(new, kind, dec, None))
            # only the primary display precision, and only if it really changed
            primary = [v for v in old_v[:2] if v not in new_v] if kind == "float" else [v for v in old_v if v not in new_v]
            for v in primary:
                config.setdefault("stale_values", []).append({
                    "value": v,
                    "reason": f"{fid} at {ref} (now {format_variants(new, kind, dec, None)[0]})",
                    "files": fact.get("required_in") or None,
                    "severity": severity,
                    "context": fact["context"],
                    "context_before": int(stale_from.get("context_chars", 60)),
                })
            derived.append({"fact": fid, "status": "derived" if primary else "unchanged",
                            "old": old_v[0], "new": format_variants(new, kind, dec, None)[0]})

    for item in config.get("stale_values", []):
        if isinstance(item, str):
            item = {"value": item}
        value = str(item["value"])
        severity = item.get("severity", "error")
        files = item.get("files")
        if not files:
            files = sorted(artifacts)
        rx = re.compile(numeric_boundary_pattern(value), re.IGNORECASE)
        context_rx = re.compile(item["context"], re.IGNORECASE) if item.get("context") else None
        for rel in files:
            path = root / rel
            if not path.exists():
                continue
            text = artifact_texts(root, rel)
            for match in rx.finditer(text):
                if item.get("context_before"):
                    # derived stale values: the fact's label must sit just before the number
                    window = text[max(0, match.start() - int(item["context_before"])):match.start()]
                else:
                    window = text[max(0, match.start() - 120):match.end() + 120]
                if context_rx and not context_rx.search(window):
                    continue
                stale_hits.append({
                    "file": rel,
                    "value": value,
                    "reason": item.get("reason", ""),
                    "severity": severity,
                    "context": text[max(0, match.start() - 80):match.end() + 80].replace("\n", " "),
                })
                if severity == "error":
                    errors += 1
                else:
                    warnings += 1
                break
    for guard in config.get("guarded", []):
        gid = guard.get("id", "guarded")
        pattern = re.compile(guard["pattern"], re.IGNORECASE)
        allowed = {normalise(str(v)) for v in guard.get("allowed", [])}
        files = guard.get("files") or sorted(artifacts)
        bad = []
        for rel in files:
            path = root / rel
            if not path.exists():
                continue
            text = artifact_texts(root, rel)
            for match in pattern.finditer(text):
                captured = match.group(1) if match.groups() else match.group(0)
                norm = normalise(captured)
                if allowed and norm not in allowed:
                    bad.append({"file": rel, "value": captured, "normalised": norm, "context": match.group(0)[:160]})
        status = "ok" if not bad else "error"
        if bad:
            errors += 1
        guarded_results.append({
            "id": gid,
            "status": status,
            "reason": guard.get("reason", ""),
            "allowed": sorted(allowed),
            "bad": bad,
        })

    if args.warn_only:
        warnings += errors
        errors = 0
    status = "error" if errors else "warning" if warnings else "ok"
    result = {
        "skill": "report-parity",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "root": str(root),
        "summary": {
            "status": status,
            "errors": errors,
            "warnings": warnings,
            "facts": len(fact_results),
            "artifacts": len(artifacts),
            "stale_hits": len(stale_hits),
            "guarded": len(guarded_results),
        },
        "facts": fact_results,
        "stale_hits": stale_hits,
        "stale_from": derived,
        "guarded": guarded_results,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "parity.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# Report parity",
        "",
        f"- status: **{status}**",
        f"- facts: **{len(fact_results)}**, artifacts: **{len(artifacts)}**",
        f"- errors: **{errors}**, warnings: **{warnings}**",
        "",
        "## Facts",
        "",
        "| Fact | Expected | Status | Missing in |",
        "|---|---|---|---|",
    ]
    for f in fact_results:
        expected = f["expected"]
        if isinstance(expected, float):
            expected = f"{expected:.4f}"
        lines.append(f"| {f['id']} | {expected} | {f['status']} | {', '.join(f['missing_in']) or '—'} |")
    lines += ["", "## Stale values", ""]
    if stale_hits:
        lines += ["| File | Value | Reason |", "|---|---|---|"]
        for h in stale_hits:
            lines.append(f"| {h['file']} | {h['value']} | {h['reason']} |")
    else:
        lines.append("No configured stale values found.")
    if guarded_results:
        lines += ["", "## Guarded patterns", ""]
        for g in guarded_results:
            lines.append(f"- **{g['id']}**: {g['status']} — {len(g['bad'])} unexpected value(s)")
    (args.out / "parity.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"report-parity: {status} (errors={errors}, warnings={warnings}, facts={len(fact_results)})")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
