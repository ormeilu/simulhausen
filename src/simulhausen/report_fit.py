"""Fit an already generated, optionally filtered Markdown report into a review comment."""

from __future__ import annotations

import io
import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlsplit

from simulhausen._comment_budget import comment_max_bytes
from simulhausen._report_locale import REPORT_LOCALES, ReportMessages
from simulhausen.reporting import REPORT_MARKER

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_CASE = re.compile(r"^<summary>(✅ PASS|❌ FAIL|⚠️ WARN) \(")
_PROBLEM = re.compile(r"^### (❌ FAIL|⚠️ [^·]+) · <b>")


@dataclass(frozen=True)
class _Case:
    start: int
    end: int
    status: str
    title: str


def _case_blocks(lines: list[str]) -> tuple[list[_Case], list[_Case]]:
    """Collect complete disclosures and visible problem sections outside the evidence."""
    cases = []
    problems = []
    problem = None
    opened: list[int] = []
    fence = ""
    in_pre = False
    for i, line in enumerate(lines):
        text = line.rstrip("\r\n")
        if not fence and (in_pre or text.startswith("<pre><code>")):
            in_pre = not text.endswith("</code></pre>")
            continue
        if match := _FENCE.match(text):
            marker, rest = match.groups()
            if not fence:
                fence = marker
            elif marker.startswith(fence) and not rest.strip():
                fence = ""
            continue
        if fence:
            continue
        has_summary = i + 1 < len(lines) and lines[i + 1].startswith("<summary>")
        disclosure = (text == "<details>" and has_summary) or text.startswith("<details><summary>")
        if not opened and (disclosure or text.startswith("### ")):
            if problem is not None:
                start, status, title = problem
                problems.append(_Case(start, i, status, title))
                problem = None
            if match := _PROBLEM.match(text):
                problem = (i, match[1], text[4:])
        if disclosure:
            opened.append(i)
        elif text == "</details>" and opened:
            start = opened.pop()
            title = lines[start + 1].strip()
            if len(opened) <= 1 and (m := _CASE.match(title)) and title.endswith("</summary>"):
                cases.append(_Case(start, i + 1, m[1], title[len("<summary>") : -len("</summary>")]))
    return (cases, problems) if not opened and not fence and not in_pre else ([], [])


def _timeline_excerpt(lines: list[str], case: _Case, headings: set[str]) -> str:
    """Keep the visible stages when the folded evidence for this case is too large."""
    for index in range(case.start + 2, case.end):
        line = lines[index].rstrip("\r\n")
        if _FENCE.match(line):
            break
        if line not in headings:
            continue
        first = index + 2
        stop = first
        while stop < case.end and lines[stop].startswith(("- ✅ ", "- ❌ ", "- ⚠️ ")):
            stop += 1
        if stop > first:
            return "".join([*lines[case.start : case.start + 2], "\n", *lines[index:stop]]) + "\n</details>\n\n"
    return ""


def _problem_checks(lines: list[str], case: _Case) -> str:
    """Keep the failed checks even when the question or reply alone exceeds the budget."""
    checks = []
    in_error = False
    for line in lines[case.start + 1 : case.end]:
        if in_error or line.startswith("<pre><code>"):
            in_error = not line.rstrip().endswith("</code></pre>")
            continue
        if line.startswith(("- ❌ ", "- ❔ ")) or (checks and line.startswith(("  — ", "  - "))):
            checks.append(line)
    if not checks:
        return ""
    return lines[case.start] + "\n" + "".join(checks) + "\n"


def _without_dialogue(lines: list[str], case: _Case) -> str:
    """The renderer places the fenced dialogue last, after the criterion results."""
    # Walk back from the closing fence so a heading quoted by the agent cannot become a cut point.
    end = case.end - 2
    while end > case.start and not lines[end].strip():
        end -= 1
    fence = lines[end].strip()
    if not re.fullmatch(r"`{3,}", fence):
        return ""
    for i in range(end - 1, case.start + 2, -1):
        if (
            lines[i].strip() == fence + "text"
            and lines[i - 2].startswith("**")
            and lines[i - 2].rstrip().endswith(":**")
        ):
            return "".join(lines[case.start : i - 2]).rstrip() + "\n\n</details>\n\n"
    return ""


def _bytes(text: str) -> int:
    return len(text.encode("utf-8"))


def fit_report(body: str, *, max_bytes: int | None = None, full_report_url: str = "", locale: str = "en") -> str:
    """Return full Markdown when it fits, then prefer failed or unverified scenarios under the budget."""
    limit = comment_max_bytes(max_bytes, locale=locale)
    msg = ReportMessages(locale)
    lines = list(io.StringIO(body, newline=""))
    if not lines or lines[0].rstrip("\r\n") != REPORT_MARKER:
        raise ValueError(msg("Expected Markdown generated by --sim-report-md"))
    if _bytes(body) <= limit:
        return body

    # Only use a supplied artifact URL as a link. Keep path punctuation out of the Markdown grammar.
    label = msg("Full report")
    tail = msg("Some details were omitted to fit the comment.") + "\n"
    if full_report_url:
        parsed = urlsplit(full_report_url)
        if parsed.scheme not in {"https", "http"} or not parsed.netloc:
            raise ValueError(msg("The full report URL must be an absolute HTTP(S) URL"))
        url = quote(full_report_url, safe=":/?#[]@!$&'*+,;=%-._~")
        tail += f"[{label}](<{url}>)\n"
    else:
        tail += msg("See the full report in the job artifacts.") + "\n"

    cases, problems = _case_blocks(lines)
    without_passed = []
    pos = 0
    for case in cases:
        if case.status == "✅ PASS":
            without_passed.extend(lines[pos : case.start])
            pos = case.end
    without_passed.extend(lines[pos:])
    reduced = "".join(without_passed).rstrip() + "\n\n" + tail
    if _bytes(reduced) <= limit:
        return reduced

    # An overview or a single dialogue can itself exceed the platform limit. Start with the verdicts.
    prefix = REPORT_MARKER + "\n"
    if len(lines) > 1 and lines[1].startswith("## "):
        heading = lines[1].rstrip() + "\n\n"
        # Generated headings contain counts and verdicts. Disregard a malformed overlong heading.
        if _bytes(prefix + heading) <= limit - 1:
            prefix += heading
    if _bytes(prefix + tail) > limit:
        short_tail = f"[{label}](<{url}>)\n" if full_report_url else ""
        if short_tail and _bytes(prefix + short_tail) <= limit:
            tail = short_tail
        else:
            tail = msg("See the full report in the job artifacts.") + "\n"
    if _bytes(prefix + tail) > limit:
        prefix = REPORT_MARKER + "\n\n"
    if not problems and len(lines) > 1 and not lines[1].startswith("## 🤖"):
        for line in lines[2:]:
            # Older reports put the one-line gate disclosure before the summary.
            if line.rstrip() == "<details>" or line.startswith(("<pre>", "### ")):
                break
            if line.startswith("## 🤖 "):
                summary = line.rstrip() + "\n\n"
                if _bytes(prefix + summary + tail) <= limit:
                    prefix += summary
                break
    remaining = limit - _bytes(prefix + tail)
    # Give every failure a title and then its checks before spending space on any dialogue.
    # Current reports already group trials and put critical cases first. Older reports
    # have only disclosures, so extract their checks and timeline when necessary.
    nonpassing = problems or [case for case in cases if case.status != "✅ PASS"]
    selected = [""] * len(nonpassing)

    # Reserve the longest possible count while allocating titles. Once every case has
    # a title we can spend those bytes on the evidence instead.
    def omitted(count: int) -> str:
        return msg("{count} additional cases in the full report", count=count) + "\n\n" if count else ""

    reserve = _bytes(omitted(len(nonpassing)))
    if reserve > remaining:
        reserve = 0
    remaining -= reserve
    notice = ""
    headings = {f"**{ReportMessages(language)('What happened')}**" for language in REPORT_LOCALES}
    levels = ("title", "problem", "full") if problems else ("title", "timeline", "checks", "full")
    for level in levels:
        for i, case in enumerate(nonpassing):
            if level != "title" and not selected[i]:
                continue
            if level == "title":
                candidate = "- " + case.title + "\n\n"
            elif level == "problem":
                candidate = _problem_checks(lines, case)
                if not candidate:
                    continue
            elif level == "timeline":
                candidate = _timeline_excerpt(lines, case, headings)
                if not candidate:
                    continue
            elif level == "checks":
                candidate = _without_dialogue(lines, case) or "".join(lines[case.start : case.end]).rstrip() + "\n\n"
            else:
                candidate = "".join(lines[case.start : case.end]).rstrip() + "\n\n"
            cost = _bytes(candidate) - _bytes(selected[i])
            if cost <= remaining:
                selected[i] = candidate
                remaining -= cost
        if level == "title" and reserve:
            notice = omitted(selected.count(""))
            remaining += reserve - _bytes(notice)
    return prefix + "".join(selected) + notice + tail


def gitlab_artifact_url(report: Path) -> str:
    """Resolve the selected report against GitLab's checkout, on runners that archive that file."""
    project = os.environ.get("CI_PROJECT_DIR")
    job = os.environ.get("CI_JOB_URL")
    if not job or not project:
        return ""
    try:
        relative = report.resolve().relative_to(Path(project).resolve())
    except ValueError:
        return ""
    return f"{job.rstrip('/')}/artifacts/file/{quote(relative.as_posix())}"
