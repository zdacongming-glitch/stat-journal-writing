"""Locate defensive prose for human review; never rewrite or certify a manuscript.

Standard library only. JSON reports contain private excerpts: keep them outside
the skill and publication repository. See references/defensive-prose.md.
"""
import argparse
from collections import Counter, defaultdict
from difflib import SequenceMatcher
import hashlib
import json
from pathlib import Path
import re
import sys

VERSION = 1
SUPPORTED = {".tex", ".md", ".txt"}
FLAGS = re.I | re.S
DEFENSE = re.compile(
    r"\b(?:does|do|did)\s+not\s+(?:establish|imply|certify|prove|cover|guarantee|claim|estimate|validate)\b"
    r"|\bnot\s+(?:an?|the)\b|\bneither\b.{0,180}?\bnor\b"
    r"|\b(?:has|have)\s+not\s+been\s+(?:proved|proven|established)\b"
    r"|\bnot\s+asserted\b|\bno\s+claim\s+is\s+made\b|\bonly\s+concerns\b"
    r"|不(?:意味着|代表|推出|涵盖|证明|保证)|并非|并不声称|仅涉及", FLAGS)
NEGATIVE = re.compile(
    r"\b(?:not|neither|without|cannot|unproved|unproven|unverified)\b"
    r"|\bno\s+\w+|\bindependent\s+of\b|不(?:是|能|涉及|适用|涵盖|意味着|代表|推出|证明|保证)"
    r"|尚未|未证明|仅限|仅涉及", FLAGS)
ADVANTAGE = re.compile(
    r"\bwithout\s+assuming\b|\brequires?\s+no\b|\bno\b.{0,100}?\bis\s+invoked\b"
    r"|\bindependent\s+of\b|无需假设|不依赖|无须", FLAGS)
AUDIT = re.compile(
    r"\b(?:this\s+(?:example|paper|study|proof)|these\s+(?:results|proofs)|we|our|they|the\s+(?:authors?|proofs?))\b"
    r".{0,200}?(?:peer[- ]review|machine\s+verif|formally\s+verif|internal\s+(?:check|audit))"
    r"|\bnot\s+a\s+simulation\b|\bdoes\s+not\s+claim\b|\bno\s+claim\s+is\s+made\b"
    r"|(?:本例|本文|我们|本证明).{0,100}?(?:同行评审|机器验证|内部核查)|不是模拟", FLAGS)
ROLE = re.compile(r"disclos|transparen|acknowledg|AI use|声明|披露|致谢", re.I)
TECHNICAL = re.compile(
    r"\\(?:newcommand|renewcommand|def\b|DeclareMath|label|input|include)"
    r"|\\begin\{(?:theorem|lemma|proposition|definition|assumption|corollary)\}"
    r"|\b(?:define[ds]?|definition|assumptions?|theorems?|lemmas?|propositions?|corollaries|corollary)\b"
    r"|定义|假设|定理|引理|推论", re.I)
INCLUDE = re.compile(r"\\(?:input|include)\s*\{([^{}]+)\}")
UNSUPPORTED = re.compile(r"\\(?:includeonly|import|subimport|subfile|inputfrom|includefrom)\b")
MATH = re.compile(
    r"(?<!\\)\$\$.*?(?<!\\)\$\$|(?<!\\)\$(?!\$).*?(?<!\\)\$"
    r"|\\\(.*?\\\)|\\\[.*?\\\]"
    r"|\\begin\{((?:equation|align|alignat|flalign|gather|multline|eqnarray)\*?|displaymath|math|array|split|aligned|alignedat|gathered|cases)\}.*?\\end\{\1\}",
    re.S)
CODE = re.compile(r"^[ \t]*(`{3,})[^\n]*\n.*?(?:^[ \t]*\1`*[ \t]*$|\Z)"
                  r"|^[ \t]*(~{3,})[^\n]*\n.*?(?:^[ \t]*\2~*[ \t]*$|\Z)"
                  r"|(?<!`)(`+)(?!`)[^\n]*?(?<!`)\3(?!`)"
                  r"|\\begin\{(verbatim\*?|lstlisting|minted|filecontents\*?)\}.*?\\end\{\4\}", re.S | re.M)
BIB = re.compile(r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}", re.S)
TEX_REF = re.compile(r"\\(?:cite\w*|[Cc]ref|ref|eqref|label|url|href)\*?(?:\[[^\]]*\])*\{[^{}]*\}")
STOP = set("the a an this that these those it is are was were be being been to of in on for by with and or nor not no does do did only neither our we claim made result results establish imply certify prove cover guarantee concern concerns all any as at from under have has its their which also".split())


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def blank(match):
    return re.sub(r"[^\n]", " ", match.group())


def without_comments(text, suffix, whole_lines_only=False):
    if suffix != ".tex":
        if whole_lines_only:
            return re.sub(r"(?m)^\s*<!--[^\n]*-->[^\S\n]*\n?", "", text)
        return re.sub(r"<!--.*?-->", blank, text, flags=re.S)
    if whole_lines_only:
        return re.sub(r"(?m)^[ \t]*%[^\n]*\n?", "", text)
    # Odd preceding backslash count escapes %, even count does not.
    chars = list(text)
    for i, char in enumerate(text):
        if char != "%":
            continue
        j = i - 1
        while j >= 0 and text[j] == "\\":
            j -= 1
        if (i - 1 - j) % 2:
            continue
        end = text.find("\n", i)
        end = len(text) if end < 0 else end
        chars[i:end] = " " * (end - i)
    return "".join(chars)


def canonical(text, suffix):
    """Only safe layout normalization; math/code and inline TeX comments exact."""
    text = text.replace("\r\n", "\n")
    protected = []
    def hold(match):
        protected.append(match.group())
        return f"\x00{len(protected)-1}\x00"
    text = CODE.sub(hold, text)
    text = MATH.sub(hold, text)
    text = without_comments(text, suffix, True)
    if suffix == ".tex":
        # Conservatively preserve inline comments and the line they can join.
        text = re.sub(r"(?m)^.*(?<!\\)%[^\n]*(?:\n[^\n]*)?", hold, text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)*", "\x01", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = text.replace("\x01", "\n\n")
    return re.sub(r"\x00(\d+)\x00", lambda m: protected[int(m[1])], text)


def visible(text, suffix):
    text = CODE.sub(blank, text)
    text = without_comments(text, suffix)
    text = BIB.sub(blank, text)
    text = MATH.sub(blank, text)
    text = TEX_REF.sub(blank, text)
    if suffix == ".md":
        headings = list(re.finditer(r"(?m)^(#{1,6})\s+(.+?)\s*#*\s*$", text))
        for index, heading in enumerate(headings):
            if heading[2].strip().lower() not in {"references", "bibliography", "参考文献"}:
                continue
            end = next((h.start() for h in headings[index+1:] if len(h[1]) <= len(heading[1])), len(text))
            text = text[:heading.start()] + re.sub(r"[^\n]", " ", text[heading.start():end]) + text[end:]
    if suffix == ".tex" and r"\begin{document}" in text:
        end = text.index(r"\begin{document}") + len(r"\begin{document}")
        text = re.sub(r"[^\n]", " ", text[:end]) + text[end:]
    return text


def paragraph_spans(raw, suffix):
    # Comment-only lines do not introduce a paragraph, but keep source offsets.
    masked = visible(raw, suffix)
    boundaries = {0, len(raw)}
    # Use original blank lines: masking a display must not manufacture a break.
    for match in re.finditer(r"\n[ \t]*\n", raw):
        boundaries.update((match.start(), match.end()))
    for match in re.finditer(r"(?m)^\s*(?:#{1,6}\s+[^\n]+|\\(?:sub)*section\*?\{[^\n]+|\\(?:begin|end)\{(?:abstract|theorem|lemma|definition|assumption|proof|figure|table)\}[^\n]*)$", raw):
        boundaries.update((match.start(), match.end()))
    points = sorted(boundaries)
    role = "body"
    quote_depth = 0
    paragraphs = []
    for start, end in zip(points, points[1:]):
        source = raw[start:end]
        if not source.strip():
            continue
        if re.match(r"\s*(?:#{1,6}\s|\\(?:sub)*section)", source):
            role = "disclosure" if ROLE.search(source) else "body"
        prose = masked[start:end]
        quote_depth += len(re.findall(r"\\begin\{(?:quote|quotation)\}", prose))
        context_role = "quotation" if quote_depth else role
        quote_depth = max(0, quote_depth - len(re.findall(r"\\end\{(?:quote|quotation)\}", prose)))
        normalized = canonical(source, suffix)
        if not normalized:
            continue
        paragraphs.append({"start": start, "end": end, "raw": source,
                           "visible": prose, "role": context_role,
                           "canonical": normalized})
    return paragraphs


def sentences(prose):
    # Masking keeps math/citation punctuation out; abbreviations need care.
    protected = re.sub(r"\b(?:e\.g|i\.e|cf|Fig|Eq|Dr|Mr|Mrs|vs|al)\.",
                       lambda m: m.group().replace(".", "\x00"), prose)
    ends = [m.end() for m in re.finditer(r"[.!?](?:[\"'”’)]*)\s+(?=[A-Z\\\"'“‘])|[。！？]", protected)]
    points = [0] + ends + [len(prose)]
    return [(a, b, prose[a:b]) for a, b in zip(points, points[1:]) if prose[a:b].strip()]


def load_sources(entry, root):
    sources, warnings, edges = {}, [], []
    active = set()
    def visit(path):
        path = path.resolve()
        try:
            relative = path.relative_to(root).as_posix()
        except ValueError:
            warnings.append(f"Input outside root: {path}")
            return
        if path in active:
            warnings.append(f"Recursive include cycle: {relative}")
            return
        if relative in sources:
            return
        if path.suffix.lower() not in SUPPORTED:
            warnings.append(f"Unsupported input type: {relative}")
            return
        try:
            raw = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as error:
            warnings.append(f"Cannot read {relative}: {error}")
            return
        sources[relative] = raw
        active.add(path)
        if path.suffix.lower() == ".tex":
            uncommented = CODE.sub(blank, without_comments(raw, ".tex"))
            if UNSUPPORTED.search(uncommented):
                warnings.append(f"Unsupported import directive: {relative}")
            matched = list(INCLUDE.finditer(uncommented))
            if len(re.findall(r"\\(?:input|include)\b", uncommented)) != len(matched):
                warnings.append(f"Unresolved input/include syntax: {relative}")
            for match in matched:
                name = match[1].strip()
                if any(c in name for c in "\\#$~{}"):
                    warnings.append(f"Dynamic include in {relative}: {name}")
                    continue
                child = Path(name)
                if not child.suffix:
                    child = child.with_suffix(".tex")
                # Root first matches TeX run from the manuscript root.
                candidates = [root / child, path.parent / child]
                target = next((p for p in candidates if p.exists()), candidates[0]).resolve()
                edges.append((relative, name, str(target)))
                visit(target)
        active.remove(path)
    visit(entry)
    return sources, sorted(set(warnings)), edges


def term_set(text):
    words = re.findall(r"[a-z][a-z0-9_-]+|[\u4e00-\u9fff]{2,}", text.lower())
    return set(w for w in words if w not in STOP)


def negative_targets(text):
    """Lexical object hints from the clause after an explicit defensive form."""
    match = DEFENSE.search(text)
    return term_set(text[match.end():]) if match else set()


def scan(entry, root=None, lines=None):
    entry = Path(entry).resolve()
    root = Path(root).resolve() if root else entry.parent
    sources, warnings, edges = load_sources(entry, root)
    try:
        entry_name = entry.relative_to(root).as_posix()
    except ValueError:
        entry_name = str(entry)
    if lines and entry_name in sources and lines[1] > len(sources[entry_name].splitlines()):
        warnings.append("Line range exceeds entry file")
    parsed = {name: paragraph_spans(raw, Path(name).suffix.lower()) for name, raw in sources.items()}
    anchors = [(name, p["canonical"]) for name, ps in parsed.items() for p in ps
               if TECHNICAL.search(p["raw"]) or MATH.search(p["raw"]) or CODE.search(p["raw"])]
    # A protected block can contain blank lines and cross paragraph boundaries.
    # Preserve its full content independently of paragraph-based prose parsing.
    anchors.extend((name, match.group()) for name, raw in sources.items()
                   for pattern in (CODE, MATH) for match in pattern.finditer(raw))
    guard = digest(json.dumps([anchors, edges], ensure_ascii=False))
    findings = []
    occurrences = Counter()
    for name, ps in parsed.items():
        raw = sources[name]
        for pi, p in enumerate(ps):
            start_line = raw.count("\n", 0, p["start"]) + 1
            end_line = raw.count("\n", 0, p["end"]-1) + 1
            if lines and (name != entry_name or end_line < lines[0] or start_line > lines[1]):
                continue
            ss = sentences(p["visible"])
            for si, (a, b, sentence) in enumerate(ss):
                if not (NEGATIVE.search(sentence) or DEFENSE.search(sentence) or AUDIT.search(sentence)):
                    continue
                reasons = []
                defense, audit, advantage = bool(DEFENSE.search(sentence)), bool(AUDIT.search(sentence)), bool(ADVANTAGE.search(sentence))
                tail = si >= len(ss) - 2
                tier = 2
                if defense and tail:
                    tier = 1
                    reasons.append("defensive_template_at_paragraph_end")
                if audit:
                    tier = 1
                    reasons.append("self_referential_workflow_language")
                if advantage:
                    reasons.append("possible_technical_advantage")
                    if not defense and not audit:
                        tier = 2
                context_role = p["role"]
                if p["raw"].lstrip().startswith(">") or re.search(r"\\begin\{(?:quote|quotation)\}", p["raw"]):
                    context_role = "quotation"
                if context_role in {"disclosure", "quotation"} and not audit:
                    tier = 2
                    reasons.append("context_requires_interpretation")
                if not reasons:
                    reasons.append("ordinary_negative_or_scope_statement")
                excerpt = p["raw"][a:b].strip()
                identity = name + "\n" + p["canonical"] + "\n" + canonical(excerpt, Path(name).suffix)
                occurrences[identity] += 1
                cid = "c-" + digest(identity + str(occurrences[identity]))[:20]
                context = [ps[j]["canonical"] for j in range(max(0, pi-1), min(len(ps), pi+2))]
                fp = digest(json.dumps([identity, context, context_role, guard], ensure_ascii=False))
                before = p["visible"][:a]
                leading = len(sentence) - len(sentence.lstrip())
                findings.append({"id": cid, "fingerprint": fp, "tier": tier, "file": name,
                                 "line": start_line + before.count("\n") + sentence[:leading].count("\n"),
                                 "paragraph": pi + 1, "paragraph_end": tail, "role": context_role,
                                 "reasons": reasons, "text": excerpt, "context": p["raw"].strip(),
                                 "neighbors": [{"line": raw.count("\n", 0, ps[j]["start"])+1,
                                                "text": ps[j]["raw"].strip()} for j in (pi-1, pi+1) if 0 <= j < len(ps)],
                                 "_visible": sentence, "_defense": defense, "_audit": audit})
    # Lexical hints, not semantic equivalence. A cluster is connected by hints.
    parent = list(range(len(findings)))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, left in enumerate(findings):
        for j in range(i):
            right = findings[j]
            if (left["file"], left["paragraph"]) == (right["file"], right["paragraph"]):
                continue
            lt, rt = term_set(left["_visible"]), term_set(right["_visible"])
            union = lt | rt
            overlap = len(lt & rt)
            targets_l, targets_r = negative_targets(left["_visible"]), negative_targets(right["_visible"])
            target_union = targets_l | targets_r
            target_overlap = len(targets_l & targets_r)
            same_target = target_overlap >= 2 and target_overlap / max(1, len(target_union)) >= .45
            similar = SequenceMatcher(None, " ".join(left["_visible"].lower().split()), " ".join(right["_visible"].lower().split())).ratio()
            if (overlap >= 2 and union and overlap / len(union) >= .45) or similar >= .88 or same_target:
                parent[find(i)] = find(j)
    clustered = defaultdict(list)
    for i in range(len(findings)):
        clustered[find(i)].append(i)
    groups = []
    for indices in clustered.values():
        if len(indices) < 2:
            continue
        members = [findings[i] for i in indices]
        gid = "g-" + digest("\n".join(sorted(m["id"] for m in members)))[:20]
        gfp = digest("\n".join(sorted(m["fingerprint"] for m in members)))
        groups.append({"id": gid, "fingerprint": gfp, "members": [m["id"] for m in members],
                       "basis": "lexical_or_object_overlap_requires_semantic_review"})
        for member in members:
            member["tier"] = 1
            member["group"] = gid
            member["reasons"].append("cross_paragraph_repeat_hint")
            member["fingerprint"] = digest(member["fingerprint"] + gfp)
    for finding in findings:
        for key in ("_visible", "_defense", "_audit"):
            del finding[key]
    return {"schema_version": VERSION,
            "spec": {"entry": str(entry), "root": str(root), "lines": list(lines) if lines else None},
            "coverage": {"complete": not warnings, "warnings": warnings,
                         "files": [{"file": name, "normalized_hash": digest(canonical(raw, Path(name).suffix))}
                                   for name, raw in sources.items()]},
            "counts": {"tier1": sum(f["tier"] == 1 for f in findings), "tier2": sum(f["tier"] == 2 for f in findings), "groups": len(groups)},
            "groups": groups, "candidates": findings,
            "limitation": "Lexical triage only; human reader and fidelity checks remain required."}


def verify(report, review=None):
    if report.get("schema_version") != VERSION or not isinstance(report.get("spec"), dict):
        raise ValueError("Unsupported or missing scan schema/spec")
    spec = report["spec"]
    current = scan(spec["entry"], spec.get("root"), spec.get("lines"))
    decisions = {}
    if review is not None:
        if review.get("schema_version") != VERSION or not isinstance(review.get("decisions"), list):
            raise ValueError("Unsupported review schema; expected decisions list")
        for decision in review["decisions"]:
            if not isinstance(decision, dict) or not isinstance(decision.get("id"), str):
                raise ValueError("Invalid decision")
            if decision["id"] in decisions:
                raise ValueError("Duplicate decision ID")
            decisions[decision["id"]] = decision
    groups = {g["id"]: g for g in current["groups"]}
    pending, accepted = [], []
    for candidate in current["candidates"]:
        if candidate["tier"] != 1:
            continue
        subject = candidate
        decision = decisions.get(candidate["id"])
        if decision is None and candidate.get("group") in decisions:
            subject = groups[candidate["group"]]
            decision = decisions[subject["id"]]
        problem = None
        if not decision:
            problem = "missing_decision"
        elif decision.get("fingerprint") != subject["fingerprint"]:
            problem = "changed_text_or_context"
        elif decision.get("action") != "keep":
            problem = "requested_edit_still_present"
        elif not isinstance(decision.get("reason"), str) or not decision["reason"].strip():
            problem = "missing_semantic_reason"
        if problem:
            pending.append({"id": candidate["id"], "file": candidate["file"], "line": candidate["line"], "reason": problem})
        else:
            accepted.append(candidate["id"])
    known = {c["id"] for c in current["candidates"]} | set(groups)
    return {"ok": current["coverage"]["complete"] and not pending,
            "coverage": current["coverage"], "counts": current["counts"],
            "accepted": accepted, "pending": pending,
            "obsolete_decisions": sorted(set(decisions)-known),
            "current_scan": current, "semantic_correctness_certified": False}


def parse_lines(value):
    try:
        start, end = map(int, value.split(":"))
    except (ValueError, TypeError):
        raise argparse.ArgumentTypeError("Use START:END with one-based positive lines")
    if start < 1 or end < start:
        raise argparse.ArgumentTypeError("Invalid line range")
    return start, end


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save_report(path, report, protected=()):
    target = Path(path).resolve()
    if target.suffix.lower() != ".json":
        raise ValueError("Reports must use a .json extension")
    if target in {Path(p).resolve() for p in protected}:
        raise ValueError("Report cannot overwrite an input or review")
    for parent in target.parents:
        try:
            is_skill = (parent / "SKILL.md").is_file()
        except OSError:
            # Windows redirected temp paths can have inaccessible ancestors.
            continue
        if is_skill:
            raise ValueError("Private reports must be outside the skill")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sp = sub.add_parser("scan")
    sp.add_argument("input", type=Path)
    sp.add_argument("--root", type=Path)
    sp.add_argument("--lines", type=parse_lines)
    sp.add_argument("--output", type=Path, required=True)
    vp = sub.add_parser("verify")
    vp.add_argument("scan", type=Path)
    vp.add_argument("--review", type=Path)
    vp.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "scan":
            result = scan(args.input, args.root, args.lines)
            save_report(args.output, result, [args.input])
            print(json.dumps({"report": str(args.output), "coverage": result["coverage"], "counts": result["counts"]}, ensure_ascii=False))
            return 0 if result["coverage"]["complete"] else 2
        result = verify(read_json(args.scan), read_json(args.review) if args.review else None)
        if args.output:
            save_report(args.output, result, [args.scan] + ([args.review] if args.review else []))
        print(json.dumps({k: v for k, v in result.items() if k != "current_scan"}, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
