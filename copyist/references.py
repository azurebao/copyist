"""Archive references (call numbers): find them in text, match them to a catalogue.

A reference found in a page is only a candidate until a person confirms it.
Syntax alone does not prove which box or folder a photograph belongs to.

Built-in patterns cover the common slash forms ("MS/12/3", "FO 371/12345");
users can add their own regular expressions for other conventions (for
example "Add MS \\d+" or "J\\d{3}-\\d{3}-\\d{4}").
"""
from __future__ import annotations

import csv
import io
import math
import re
from collections import Counter

COMPONENT = r"[A-Za-z0-9]+(?:[._][A-Za-z0-9]+)*"
SLASH = re.compile(r"(?<![\w/:.-])([A-Za-z][A-Za-z0-9]*(?:\s*/\s*" + COMPONENT + r")+)(?![\w/])(?!\s*/)")
SPACED = re.compile(r"(?<![\w/:.-])((?:[A-Z][A-Za-z]*\s+){0,2}[A-Z][A-Za-z]*)\s+(\d+(?:\s*/\s*" + COMPONENT + r")+)(?![\w/])(?!\s*/)")
RANGE_AFTER = re.compile(r"\s*[-–—]\s*(?:\d|[A-Za-z]+\s*/)")
MAX_PATTERN = 300

# Common English words only; they are skipped when matching page text to catalogue titles.
STOP = set("""a an the and or but of for from with without to in on at by as is are was were be been this that
these those which who whom whose into onto also includes including regarding re per about over under between
it its their there here not no yes all any some each other such than then so very can may might will would should
could shall must do does did done has have had having new one two three part parts various etc""".split())


def compile_custom(lines):
    """User patterns, one regular expression per line. Bad lines raise ValueError naming the line."""
    patterns = []
    for number, line in enumerate((lines or "").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if len(line) > MAX_PATTERN:
            raise ValueError(f"Pattern on line {number} is too long")
        try:
            patterns.append(re.compile(line))
        except re.error as exc:
            raise ValueError(f"Pattern on line {number} is not a valid regular expression: {exc}") from None
    return patterns


def normalise(label: str) -> str:
    """Compare references without case or spacing differences around separators."""
    text = re.sub(r"\s*([/\-:._])\s*", r"\1", str(label or "").strip().upper())
    return re.sub(r"\s+", " ", text)


def find_references(text, custom=()):
    """Candidate references in reading order, de-duplicated.

    Each: {"label", "raw", "kind", "prefix", "numbers"}.
    """
    if not isinstance(text, str) or not text:
        return []
    found = []

    def overlaps(start):
        return any(a <= start < b for a, b, _ in found)

    for pattern in custom:
        for m in pattern.finditer(text):
            raw = m.group(1) if m.groups() else m.group(0)
            if raw.strip() and not overlaps(m.start()):
                found.append((m.start(), m.end(), {"label": normalise(raw), "raw": raw, "kind": "custom",
                                                   "prefix": None, "numbers": re.findall(r"\d+", raw)}))
    for pattern, kind in ((SPACED, "spaced"), (SLASH, "slash")):
        for m in pattern.finditer(text):
            if overlaps(m.start()) or RANGE_AFTER.match(text[m.end():]):
                continue  # a range is not a single reference; do not take its first end
            raw, start = m[0], m.start()
            if kind == "spaced":
                # The prefix starts at its first all-capital word: "See HO 45/3" -> "HO 45/3".
                # "On 12/3/1965" has none and is a date in prose. Forms such as "Add MS" need a custom pattern.
                lead = re.search(r"\b[A-Z][A-Z0-9]+\b", m[1])
                if not lead:
                    continue
                start = m.start(1) + lead.start()
                raw = text[start:m.end()]
                prefix = re.sub(r"\s+", " ", m[1][lead.start():]).upper()
                parts = re.split(r"\s*/\s*", m[2])
                label = prefix + " " + "/".join(parts).upper()
                numbers = parts
            else:
                parts = re.split(r"\s*/\s*", raw)
                lead = 1
                while lead < len(parts) and parts[lead].isalpha():
                    lead += 1
                prefix = "/".join(parts[:lead]).upper()
                numbers = parts[lead:]
                label = "/".join(parts).upper()
            if not any(p.isdigit() for p in numbers):
                continue
            found.append((start, m.end(), {"label": label, "raw": raw, "kind": kind,
                                               "prefix": prefix, "numbers": [n.upper() for n in numbers]}))
    unique = {}
    for _, _, row in sorted(found, key=lambda x: x[0]):
        unique.setdefault(normalise(row["label"]), row)
    return list(unique.values())


def _parts(label):
    rows = find_references(label)
    return rows[0] if len(rows) == 1 and normalise(rows[0]["raw"]) == normalise(label) else None


def in_range(label, span):
    """Whether `label` is inside a catalogue span such as "HO 45/1-40" or "MS/3/1-MS/3/9".

    Only explicit, equal-depth numeric endpoints count; a parent never covers all its children.
    """
    if not isinstance(span, str) or not span.strip():
        return False
    if normalise(label) == normalise(span):
        return True
    left = _parts(label)
    compact = span.strip().replace("–", "-").replace("—", "-")
    if not left or compact.count("-") != 1:
        return False
    start_text, end_text = (s.strip() for s in compact.split("-"))
    start = _parts(start_text)
    if not start:
        return False
    nums = start["numbers"]
    end = _parts(end_text)
    if end:
        if end["prefix"] != start["prefix"]:
            return False
        endnums = end["numbers"]
    else:
        tail = re.split(r"\s*/\s*", end_text)
        if not all(p.isdigit() for p in tail) or len(tail) > len(nums):
            return False
        endnums = nums[:-len(tail)] + tail
    if left["prefix"] != start["prefix"] or not (len(left["numbers"]) == len(nums) == len(endnums)):
        return False
    if not all(p.isdigit() for p in left["numbers"] + nums + endnums):
        return False
    a, b, n = (tuple(map(int, x)) for x in (nums, endnums, left["numbers"]))
    return a <= n <= b


# Catalogue (finding aid) -----------------------------------------------------

HEADERS = {
    "reference": ("reference", "ref", "call number", "callnumber", "call_number", "shelfmark", "identifier",
                  "id", "档号", "编号", "索书号", "参考号"),
    "title": ("title", "name", "题名", "标题", "名称"),
    "date": ("date", "dates", "date range", "year", "日期", "年代", "时间"),
    "description": ("description", "scope", "scope and content", "notes", "note", "summary", "描述", "内容", "备注", "摘要"),
}


def parse_catalogue(raw: bytes):
    """A CSV finding aid -> entries. Needs a reference column; title, date, description optional."""
    text = raw.decode("utf-8-sig", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    if not rows:
        raise ValueError("The catalogue file is empty")
    header = [h.strip().lower() for h in rows[0]]
    columns = {}
    for key, names in HEADERS.items():
        for i, h in enumerate(header):
            if h in names and i not in columns.values():
                columns[key] = i
                break
    if "reference" not in columns:
        raise ValueError("The catalogue needs a column named reference (or call number, shelfmark, 档号)")
    entries = []
    for row in rows[1:]:
        value = lambda k: row[columns[k]].strip() if k in columns and columns[k] < len(row) else ""
        if value("reference"):
            entries.append({"reference": value("reference"), "title": value("title"),
                            "date": value("date"), "description": value("description")})
    if not entries:
        raise ValueError("No rows with a reference were found")
    return entries


def catalogue_matches(entries, label):
    """Entries whose reference equals `label` or whose range contains it."""
    key = normalise(label)
    exact = [e for e in entries if normalise(e["reference"]) == key]
    return exact or [e for e in entries if in_range(label, e["reference"])]


def words(text):
    return [w for w in re.findall(r"[^\W\d_]{3,}", (text or "").lower()) if w not in STOP]


def suggest(entries, text, *, custom=(), limit=5):
    """Catalogue entries that may describe a page, best first. Proposals only.

    A reference printed on the page outranks shared words; shared words are weighted
    by rarity across the catalogue (rare words say more).
    """
    if not entries or not (text or "").strip():
        return []
    refs = [r["label"] for r in find_references(text, custom)]
    df = Counter()
    vocab = []
    for e in entries:
        ws = set(words(e["title"] + " " + e["description"]))
        vocab.append(ws)
        df.update(ws)
    page = set(words(text))
    out = []
    for entry, ws in zip(entries, vocab):
        hits = page & ws
        score = sum(1 + math.log((len(entries) + 1) / (df[w] + 1)) for w in hits)
        printed = [r for r in refs if normalise(r) == normalise(entry["reference"]) or in_range(r, entry["reference"])]
        if printed:
            score += 1000
        if score <= 0 or (not printed and len(hits) < 2):
            continue
        out.append({**entry, "score": round(score, 2), "printed_reference": printed[0] if printed else None,
                    "shared_words": sorted(hits)[:12]})
    return sorted(out, key=lambda e: (-e["score"], e["reference"]))[:limit]
