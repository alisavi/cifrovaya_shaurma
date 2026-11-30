#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Scan reports and notebooks for causal wording and check hypothesis verdicts."""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_CAUSAL = [
    r"вызыва(?:ет|ют|л|ла|ть|ющий|ющая)",
    r"влия(?:ет|ют|л|ла|ть|ющий|ющая)",
    r"привод(?:ит|ят|ил|ила|ящий) к",
    r"воздейств(?:ует|уют|овал|ующий)",
    r"причин(?:яет|яют|ил|ила|яющий)",
    r"влияни(?:е|я|ю|ем|и)\b",
    r"воздействи(?:е|я|ю|ем|и)\b",
    r"\bcauses?\b",
    r"\bcaused\b",
    r"\bleads? to\b",
    r"\bled to\b",
    r"\bresults? in\b",
    r"\bresulted in\b",
    r"\bincreases? (?:the )?risk\b",
    r"\bdecreases? (?:the )?risk\b",
    r"\baffects?\b",
    r"\baffected\b",
    r"\beffect of\b",
    r"\bimpact of\b",
    r"\bimpacts? on\b",
]

DEFAULT_NEGATIONS = [
    "не ", "нет ", "нельзя", "неверно", "а не", "без",
    "no ", "not ", "never ", "without ", "rather than", "instead of",
    "does not", "do not", "did not", "is not", "are not", "cannot", "can't",
    "no causal", "not causal", "не причин", "не является причин",
]

DEFAULT_GLOBS = [
    "report/*.html", "report/*.md", "README.md", "review/*.md",
    "handover/*.md", "notebook.ipynb", "*.md",
]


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
        source = cell.get("source", "")
        parts.append("".join(source) if isinstance(source, list) else str(source))
    return "\n".join(parts)


def extract_text(path: Path) -> str:
    raw = path.read_text(encoding="utf-8", errors="replace")
    suffix = path.suffix.lower()
    if suffix in {".html", ".htm"}:
        return re.sub(r"\s+", " ", clean_html(raw))
    if suffix == ".ipynb":
        return notebook_text(raw)
    return raw


def sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text)
    parts = re.split(r"(?<=[.!?])\s+|;\s+|\n+", text)
    return [p.strip() for p in parts if p.strip()]


NEGATION_WINDOW_WORDS = 3
REPORTING_NEGATION = re.compile(
    r"(?:\bне|\bнельзя|\bnot|\bno|\bnever|\bcannot|n't)\s+(?:[\w'’-]+\s+){0,2}"
    r"(?:claim\w*|say\w*|show\w*|prove\w*|suggest\w*|impl\w*|mean\w*|establish\w*|"
    r"утвержд\w*|сказать|говор\w*|доказ\w*|означа\w*|следует|показыва\w*)"
    r"[^.!?;]{0,80}$",
    re.IGNORECASE,
)


def is_negated(sentence: str, start: int, negations: list[str]) -> bool:
    """True only when a negation sits right before the causal verb.

    Single-word cues ("не", "not", ...) must be among the last
    NEGATION_WINDOW_WORDS words before the match; multi-word cues
    ("rather than", "does not", ...) must lie inside that window. A negation
    elsewhere in the sentence ("we have no weights, but X causes Y") does not
    excuse the claim, and comparatives such as "чем" are not negations.
    """
    prefix = sentence[:start].lower()
    # "We do not claim that X causes Y" / "Нельзя утверждать, что X влияет":
    # a negated reporting verb negates the clause it introduces.
    if REPORTING_NEGATION.search(prefix):
        return True
    # A negation only counts inside the same clause ("данных нет, сон влияет").
    clause = re.split(r"[,;:—–()]|\bbut\b|\bно\b|\bhowever\b|\bоднако\b", prefix)[-1]
    words = re.findall(r"[\w'’-]+", clause)
    window_words = words[-NEGATION_WINDOW_WORDS:]
    window_text = " ".join(window_words)
    for cue in negations:
        cue = cue.strip().lower()
        if not cue or cue == "чем":
            continue
        if " " in cue:
            if re.search(rf"(?:^|\s){re.escape(cue)}(?:\s|$)", window_text):
                return True
        elif cue in window_words:
            return True
    return False


def scan_causal(texts: dict[str, str], patterns: list[str], negations: list[str]) -> tuple[list, list]:
    claims, negated = [], []
    compiled = [(p, re.compile(p, re.IGNORECASE)) for p in patterns]
    for file, text in texts.items():
        for sentence in sentences(text):
            for pattern, rx in compiled:
                for match in rx.finditer(sentence):
                    item = {
                        "file": file,
                        "sentence": sentence,
                        "match": match.group(0),
                        "pattern": pattern,
                    }
                    if is_negated(sentence, match.start(), negations):
                        negated.append(item)
                    else:
                        claims.append(item)
    return claims, negated


def resolve_expected(h: dict, root: Path | None):
    """Expected verdict from data (``expected_from``) or a static ``expected``.

    ``expected_from = {"file": "out/metrics.json", "path": "hypotheses.H2"}``
    reads the verdict the pipeline computed, so a rerun that legitimately
    changes a conclusion moves the expectation with it instead of failing.
    Returns (expected, source, error).
    """
    src = h.get("expected_from")
    if not src:
        return h.get("expected"), ("static" if h.get("expected") else None), None
    if root is None:
        return None, "expected_from", "expected_from needs --root"
    path = root / src["file"]
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        for part in str(src["path"]).split("."):
            value = value[part]
        if isinstance(value, dict):
            value = value.get("verdict")
        return str(value), f"{src['file']}:{src['path']}", None
    except Exception as exc:  # noqa: BLE001 - report the actual problem
        return None, f"{src.get('file')}:{src.get('path')}", f"expected_from unresolved: {exc}"


def scan_hypotheses(texts: dict[str, str], hypotheses: list[dict], root: Path | None = None) -> list[dict]:
    results = []
    for h in hypotheses:
        hid = str(h.get("id", "")).strip()
        if not hid:
            continue
        id_rx = re.compile(rf"\b{re.escape(hid)}\b", re.IGNORECASE)
        categories = h.get("patterns") or {}
        priority = h.get("priority") or list(categories.keys())
        evidence = []
        for file, text in texts.items():
            for sentence in sentences(text):
                if not id_rx.search(sentence):
                    continue
                category = None
                for name in priority:
                    rx = re.compile(str(categories.get(name, "")), re.IGNORECASE)
                    if rx.search(sentence):
                        category = name
                        break
                if category:
                    evidence.append({"file": file, "sentence": sentence, "verdict": category})
        observed = {e["verdict"] for e in evidence}
        found = next((name for name in priority if name in observed), None)
        expected, expected_source, expected_error = resolve_expected(h, root)
        required_in = h.get("required_in") or []
        present_files = {e["file"] for e in evidence}
        status = "ok"
        gap = []
        if expected_error:
            status = "error"
            gap.append(expected_error)
        elif expected_source == "static":
            gap.append("static expected verdict in config; prefer expected_from (computed by the pipeline)")
        if found is None:
            status = "warning"
            gap.append("verdict not found")
        elif expected and found != expected:
            status = "error"
            gap.append(f"expected {expected!r}, found {found!r}")
        missing_required = [f for f in required_in if f not in present_files]
        if missing_required:
            status = "error"
            gap.append(f"verdict missing from required files: {missing_required}")
        distinct = sorted({e["verdict"] for e in evidence})
        if len(distinct) > 1 and not h.get("allow_multiple"):
            status = "error"
            gap.append(f"conflicting verdicts: {distinct}")
        results.append({
            "id": hid,
            "expected": expected,
            "expected_source": expected_source,
            "found": found,
            "status": status,
            "gap": gap,
            "evidence": evidence,
        })
    return results


def collect_files(root: Path, globs: list[str], ignore: list[str]) -> list[Path]:
    files: list[Path] = []
    seen = set()
    for pattern in globs:
        for path in root.glob(pattern):
            if not path.is_file() or path in seen:
                continue
            rel = path.relative_to(root).as_posix()
            if any(re.fullmatch(ig, rel) for ig in ignore):
                continue
            if path.suffix.lower() not in {".md", ".html", ".htm", ".ipynb", ".txt"}:
                continue
            seen.add(path)
            files.append(path)
    return sorted(files)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, type=Path)
    ap.add_argument("--config", type=Path)
    ap.add_argument("--out", type=Path, default=Path("review"))
    ap.add_argument("--warn-only", action="store_true")
    args = ap.parse_args()

    config: dict[str, Any] = {}
    if args.config:
        config = json.loads(args.config.read_text(encoding="utf-8"))
    globs = config.get("text_globs") or DEFAULT_GLOBS
    ignore = config.get("ignore_files") or []
    patterns = config.get("causal_patterns") or DEFAULT_CAUSAL
    negations = config.get("negation_cues") or DEFAULT_NEGATIONS
    hypotheses = config.get("hypotheses") or []

    files = collect_files(args.root, globs, ignore)
    texts = {}
    for path in files:
        texts[path.relative_to(args.root).as_posix()] = extract_text(path)

    claims, negated = scan_causal(texts, patterns, negations)
    hyp = scan_hypotheses(texts, hypotheses, args.root)

    errors = len(claims) + sum(1 for h in hyp if h["status"] == "error")
    warnings = sum(1 for h in hyp if h["status"] == "warning")
    if args.warn_only:
        errors, warnings = 0, errors + warnings
    status = "error" if errors else "warning" if warnings else "ok"
    result = {
        "skill": "claims-guard",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "root": str(args.root),
        "summary": {
            "status": status,
            "errors": errors,
            "warnings": warnings,
            "files_scanned": len(files),
            "causal_claims": len(claims),
            "negated_mentions": len(negated),
            "hypotheses_checked": len(hyp),
        },
        "causal_claims": claims,
        "negated_mentions": negated,
        "hypotheses": hyp,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "claims.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# Claims guard",
        "",
        f"- status: **{status}**",
        f"- files scanned: **{len(files)}**",
        f"- causal claims: **{len(claims)}** (negated mentions: {len(negated)})",
        "",
        "## Causality",
        "",
    ]
    if claims:
        lines += ["| File | Claim | Match |", "|---|---|---|"]
        for c in claims:
            lines.append(f"| {c['file']} | {c['sentence'][:180]} | {c['match']} |")
    else:
        lines.append("No non-negated causal wording found.")
    lines += ["", "## Hypotheses", ""]
    if hyp:
        lines += ["| ID | Expected | Found | Status | Gap |", "|---|---|---|---|---|"]
        for h in hyp:
            lines.append(f"| {h['id']} | {h['expected']} | {h['found']} | {h['status']} | {'; '.join(h['gap'])} |")
    else:
        lines.append("No hypothesis ledger configured.")
    (args.out / "claims.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"claims-guard: {status} (errors={errors}, warnings={warnings}, causal={len(claims)})")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
