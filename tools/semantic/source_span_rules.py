"""Portable deterministic boundary rules ported from the R6.13 development prototypes."""
import re
import hashlib

def require(condition, message):
    if not condition:
        raise RuntimeError(message)

def text_sha(text):
    return hashlib.sha256(
        text.encode("utf-8")
    ).hexdigest()

NUMBERED_TITLE = re.compile(
    r"^\s*\d{1,2}[.)]\s+\S"
)

PROMPT_MARKER = re.compile(
    r"^\s*(?:\*{1,2})?"
    r"prompt(?:\s+\d+)?"
    r"(?:\*{1,2})?\s*:\s*$",
    re.IGNORECASE
)

SECTION = re.compile(
    r"^\s*#{1,6}\s*"
    r"(ROLE|TASK|STEPS|RULES|"
    r"INFORMATION ABOUT ME|OUTPUT FORMAT)"
    r"\s*:\s*$",
    re.IGNORECASE
)

REQUIRED_SECTIONS = [
    "ROLE",
    "TASK",
    "STEPS",
    "RULES",
    "INFORMATION ABOUT ME",
    "OUTPUT FORMAT"
]

ATTRIBUTION = re.compile(
    r"^\s*@[A-Za-z0-9_.]+\s*$"
)

INTERFACE_LABEL = re.compile(
    r"^\s*(?:SUBJECT|STYLE|LIGHTING|"
    r"CAMERA|COMPOSITION|ASPECT RATIO|"
    r"SETTINGS|MODEL|SEED|SAMPLER)"
    r"\s*:?\s*$",
    re.IGNORECASE
)

INTERFACE_CONTEXT = re.compile(
    r"\b(?:prompt builder|selected settings|"
    r"select an option|choose a style)\b",
    re.IGNORECASE
)

EDUCATIONAL_HEADING = re.compile(
    r"^\s*(?:Lesson\s+\d+|"
    r"Why it works|Examples include|"
    r"Best for|Use it when|Pro tip)"
    r"\b",
    re.IGNORECASE
)

EXTERNAL_BOUNDARY = re.compile(
    r"^\s*(?:Why it works|Best for|"
    r"Use it when|Swipe|Follow|"
    r"Save this|Comment below)\b",
    re.IGNORECASE
)

INSTRUCTION_START = re.compile(
    r"^\s*[\"“]\s*"
    r"(?:I\b|act\b|assume\b|you\b|"
    r"create\b|write\b|generate\b|"
    r"analyze\b|analyse\b|help\b|"
    r"explain\b|design\b|build\b|"
    r"give\b|make\b|imagine\b|"
    r"skip\b|think\b)",
    re.IGNORECASE
)

def segment_text(text):

    require(
        isinstance(text, str) and bool(text.strip()),
        "Empty or invalid evidence text"
    )

    passages = []
    offset = 0

    # Preserve all original Unicode characters and
    # line separators. No normalization is applied.

    for fragment in text.splitlines(keepends=True):

        end = offset + len(fragment)

        passages.append({
            "passage_id": len(passages) + 1,
            "start": offset,
            "end_exclusive": end,
            "text": fragment
        })

        offset = end

    require(
        offset == len(text),
        "Segmentation coverage mismatch"
    )

    require(
        "".join(p["text"] for p in passages) == text,
        "Segmentation replay mismatch"
    )

    return passages

def make_evidence(
    post_id,
    channel,
    page,
    text,
    provenance
):

    require(
        channel in {
            "visual",
            "visual_cross_layout",
            "html"
        },
        "Unsupported evidence channel"
    )

    require(
        isinstance(post_id, str) and post_id,
        "Invalid source identity"
    )

    if channel == "html":

        require(
            page is None,
            "HTML evidence must not have a page number"
        )

        evidence_id = f"{post_id}__html"

    else:

        require(
            type(page) is int and page > 0,
            "Invalid visual page"
        )

        evidence_id = f"{post_id}__p{page:02d}__visual"

    return {
        "evidence_id": evidence_id,
        "post_id": post_id,
        "channel": channel,
        "page": page,
        "source_text": text,
        "source_text_sha256": text_sha(text),
        "provenance": provenance,
        "passages": segment_text(text)
    }

def validate_evidence(evidence):

    require(
        isinstance(evidence, dict),
        "Invalid evidence object"
    )

    identity = evidence["evidence_id"]
    text = evidence["source_text"]
    passages = evidence["passages"]

    require(
        isinstance(identity, str) and identity,
        "Invalid evidence identity"
    )

    require(
        isinstance(text, str),
        "Invalid source text"
    )

    require(
        text_sha(text)
        == evidence["source_text_sha256"],
        "Source digest mismatch"
    )

    require(
        isinstance(passages, list),
        "Invalid passage inventory"
    )

    cursor = 0

    for expected_id, passage in enumerate(
        passages, start=1
    ):

        pid = passage["passage_id"]
        start = passage["start"]
        end = passage["end_exclusive"]

        require(
            type(pid) is int and pid == expected_id,
            "Noncanonical passage identity"
        )

        require(
            type(start) is int
            and type(end) is int,
            "Invalid passage offsets"
        )

        require(
            start == cursor
            and start < end <= len(text),
            "Passage partition violation"
        )

        require(
            passage["text"] == text[start:end],
            "Passage text mismatch"
        )

        cursor = end

    require(
        cursor == len(text),
        "Incomplete source segmentation"
    )

    return text, passages

def make_proposal(
    text,
    start,
    end,
    rule,
    rationale
):

    require(
        0 <= start < end <= len(text),
        "Invalid proposed source span"
    )

    body = text[start:end]

    require(
        bool(body.strip()),
        "Empty proposed prompt"
    )

    return {
        "start": start,
        "end_exclusive": end,
        "source_text": body,
        "source_text_sha256": text_sha(body),
        "rule_id": rule,
        "rationale": rationale,
        "status": "boundary_proposal_pending_review",
        "mongodb_write_authorized": False
    }

def quoted_block(text, start, limit):

    require(
        0 <= start <= limit <= len(text),
        "Invalid quote search range"
    )

    while start < limit and text[start].isspace():
        start += 1

    if start >= limit:
        return None

    opening = text[start]

    if opening not in ('"', '“'):
        return None

    closing = '"' if opening == '"' else '”'

    possible = []

    for index in range(start + 1, limit):

        if text[index] != closing:
            continue

        tail = text[index + 1:limit]

        # A closing quotation mark must terminate
        # its physical line or the search range.
        first_line = tail.split("\n", 1)[0]

        if not first_line.strip():
            possible.append(index + 1)

    # Multiple plausible closing boundaries
    # are deliberately unresolved.
    if len(possible) != 1:
        return None

    end = possible[0]

    return start, end

def numbered_quoted_proposals(text, passages):

    proposals = []

    for index, passage in enumerate(passages[:-1]):

        if not NUMBERED_TITLE.match(
            passage["text"]
        ):
            continue

        following = passages[index + 1]

        if not INSTRUCTION_START.match(
            following["text"]
        ):
            continue

        span = quoted_block(
            text,
            following["start"],
            following["end_exclusive"]
        )

        if span is None:
            continue

        proposals.append(
            make_proposal(
                text,
                span[0],
                span[1],
                "DBR-001",
                "Numbered title followed by a "
                "complete quoted instruction"
            )
        )

    # Require multiple independently recognized
    # title/body pairs for this route.
    return proposals if len(proposals) >= 2 else []

def structured_proposals(text, passages):

    sections = []

    for passage in passages:

        match = SECTION.match(
            passage["text"].rstrip("\r\n")
        )

        if match:

            sections.append((
                match.group(1).upper(),
                passage
            ))

    if [name for name, _ in sections] != REQUIRED_SECTIONS:
        return []

    first = sections[0][1]
    final = sections[-1][1]

    # Every required section must have content.
    for index, (_, heading) in enumerate(sections):

        end = (
            sections[index + 1][1]["start"]
            if index + 1 < len(sections)
            else len(text)
        )

        if not text[
            heading["end_exclusive"]:end
        ].strip():
            return []

    start = first["start"]
    end = len(text)

    # Do not silently include external footer
    # material following the final section.
    for passage in passages:

        if passage["start"] <= final["start"]:
            continue

        value = passage["text"]

        if (
            ATTRIBUTION.match(value)
            or EXTERNAL_BOUNDARY.match(value)
        ):

            end = passage["start"]
            break

    if not text[
        final["end_exclusive"]:end
    ].strip():
        return []

    return [
        make_proposal(
            text,
            start,
            end,
            "DBR-002",
            "Complete ordered six-section template; "
            "internal numbered steps retained"
        )
    ]

def explicit_marker_proposals(text, passages):

    proposals = []

    for index, passage in enumerate(passages):

        if not PROMPT_MARKER.match(
            passage["text"].rstrip("\r\n")
        ):
            continue

        start = passage["end_exclusive"]
        limit = len(text)

        for following in passages[index + 1:]:

            value = following["text"]

            if (
                PROMPT_MARKER.match(value)
                or EXTERNAL_BOUNDARY.match(value)
                or ATTRIBUTION.match(value)
            ):

                limit = following["start"]
                break

        span = quoted_block(
            text,
            start,
            limit
        )

        if span is None:
            continue

        proposals.append(
            make_proposal(
                text,
                span[0],
                span[1],
                "DBR-004",
                "Explicit Prompt marker followed "
                "by a bounded quoted body"
            )
        )

    return proposals

def partition(text, proposals):

    coverage = []
    cursor = 0

    ordered = sorted(
        proposals,
        key=lambda row: row["start"]
    )

    def add_review(start, end):

        if end <= start:
            return

        value = text[start:end]

        coverage.append({
            "classification": (
                "structural_whitespace"
                if not value.strip()
                else "unresolved_review"
            ),
            "start": start,
            "end_exclusive": end,
            "text": value
        })

    for proposal in ordered:

        start = proposal["start"]
        end = proposal["end_exclusive"]

        require(
            cursor <= start < end <= len(text),
            "Overlapping or invalid proposals"
        )

        add_review(cursor, start)

        require(
            proposal["source_text"] == text[start:end],
            "Proposal text differs from source"
        )

        coverage.append({
            "classification": "proposed_prompt",
            "start": start,
            "end_exclusive": end,
            "text": text[start:end],
            "rule_id": proposal["rule_id"]
        })

        cursor = end

    add_review(cursor, len(text))

    require(
        "".join(row["text"] for row in coverage)
        == text,
        "Exact source replay failed"
    )

    cursor = 0

    for row in coverage:

        require(
            row["start"] == cursor,
            "Coverage gap or overlap"
        )

        require(
            row["text"] == text[
                row["start"]:row["end_exclusive"]
            ],
            "Coverage text mismatch"
        )

        cursor = row["end_exclusive"]

    require(
        cursor == len(text),
        "Incomplete source coverage"
    )

    return coverage

def analyze_base(evidence):

    text, passages = validate_evidence(evidence)

    interface_labels = sum(
        bool(INTERFACE_LABEL.match(row["text"]))
        for row in passages
    )

    interface_context = bool(
        INTERFACE_CONTEXT.search(text)
    )

    interface_signal = (
        interface_labels >= 3
        and interface_context
    )

    educational_signal = any(
        EDUCATIONAL_HEADING.match(row["text"])
        for row in passages
    )

    routes = {
        "DBR-001":
            numbered_quoted_proposals(text, passages),
        "DBR-002":
            structured_proposals(text, passages),
        "DBR-004":
            explicit_marker_proposals(text, passages)
    }

    active = [
        rule for rule, rows in routes.items()
        if rows
    ]

    proposals = []

    if interface_signal:

        route = (
            "conflicting_interface_and_prompt_signals"
            if active
            else "interface_review"
        )

    elif len(active) > 1:

        route = "conflicting_boundary_rules_review"

    elif len(active) == 1:

        route = active[0]
        proposals = routes[route]

    elif educational_signal:

        route = "educational_review"

    else:

        route = "unresolved_review"

    coverage = partition(text, proposals)

    return {
        "evidence_id": evidence["evidence_id"],
        "post_id": evidence["post_id"],
        "page": evidence["page"],
        "source_channel": evidence["channel"],
        "source_text_sha256":
            evidence["source_text_sha256"],
        "provenance": evidence["provenance"],
        "route": route,
        "active_boundary_rules": active,
        "interface_labels": interface_labels,
        "interface_signal": interface_signal,
        "educational_signal": educational_signal,
        "proposals": proposals,
        "coverage": coverage,
        "coverage_replay_passed": True,
        "semantic_accuracy_verified": False,
        "mongodb_write_authorized": False
    }

def fixture(text):

    passages = []
    cursor = 0

    for index, line in enumerate(
        text.splitlines(keepends=True),
        1
    ):

        passages.append({
            "passage_id": index,
            "start": cursor,
            "end_exclusive": cursor + len(line),
            "text": line
        })

        cursor += len(line)

    return passages

RULE_ID = "DBR-005"

NUMBERED_MARKER = re.compile(
    r"^[ \t]*"
    r"(?:\d+[.)][ \t]+prompt"
    r"|prompt[ \t]+\d+)"
    r"[ \t]*:?[ \t]*$",
    re.IGNORECASE
)

COPY_PASTE_MARKER = re.compile(
    r"^[ \t]*"
    r"(?:copy this into chatgpt"
    r"|paste to chatgpt)"
    r":[ \t]*(?=$|[\"“])",
    re.IGNORECASE
)

INSTRUCTION_OPENING = re.compile(
    r'^[\"“][ \t\n\r]*'
    r"(?:I\b|act\b|assume\b|you\b|"
    r"create\b|write\b|generate\b|"
    r"analyze\b|analyse\b|help\b|"
    r"explain\b|design\b|build\b|"
    r"give\b|make\b|imagine\b|"
    r"think\b|before\b)",
    re.IGNORECASE
)

EDUCATIONAL_CONTEXT = re.compile(
    r"^[ \t]*"
    r"(?:example\b|examples\b|"
    r"bad prompt\b|good prompt\b|"
    r"weak prompt\b|strong prompt\b|"
    r"lesson\b|tutorial\b|"
    r"prompt example\b)",
    re.IGNORECASE
)

SWIPE_BOUNDARY = re.compile(
    r"^[ \t]*[<>←→]*[ \t]*swipe\b",
    re.IGNORECASE
)

def physical_lines(text):

    result = []
    offset = 0

    for line in text.splitlines(
        keepends=True
    ):

        end = offset + len(line)

        result.append({
            "text": line.rstrip("\r\n"),
            "start": offset,
            "end": end
        })

        offset = end

    require(
        offset == len(text),
        "Physical line accounting mismatch"
    )

    return result

def marker_start(line):

    value = line["text"]

    if NUMBERED_MARKER.fullmatch(value):

        return line["end"]

    match = COPY_PASTE_MARKER.match(value)

    if match:

        return line["start"] + match.end()

    return None

def external_boundary(value):

    return bool(
        ATTRIBUTION.match(value)
        or value.lstrip().startswith("@")
        or EXTERNAL_BOUNDARY.match(value)
        or SWIPE_BOUNDARY.match(value)
    )

def stage_a_spans(text):

    lines = physical_lines(text)

    markers = []

    for index, line in enumerate(lines):

        start = marker_start(line)

        if start is not None:

            markers.append(
                (index, start)
            )

    # Multiple alternative marker regions are
    # intentionally left unresolved.

    if len(markers) != 1:
        return []

    index, start = markers[0]

    # Do not promote tutorial examples or
    # explicitly educational comparisons.

    if any(
        EDUCATIONAL_CONTEXT.match(
            row["text"]
        )
        for row in lines[:index]
    ):
        return []

    # Mixed canonical and alternative markers
    # remain subject to review.

    if any(
        PROMPT_MARKER.fullmatch(
            row["text"]
        )
        for row in lines
    ):
        return []

    limit = len(text)

    for row in lines[index + 1:]:

        value = row["text"]

        if (
            external_boundary(value)
            or EDUCATIONAL_CONTEXT.match(value)
        ):

            limit = row["start"]
            break

    if not 0 <= start < limit <= len(text):
        return []

    # Reuse the original frozen quotation logic.
    # No generated text and no reconstruction.

    span = quoted_block(
        text,
        start,
        limit
    )

    if span is None:
        return []

    left, right = span

    body = text[left:right]

    if not INSTRUCTION_OPENING.match(body):
        return []

    if not body[1:-1].strip():
        return []

    return [(left, right)]

def analyze(evidence):

    original = analyze_base(evidence)

    # Stage A does not alter an existing proposal,
    # an interface decision or an educational route.

    if original["proposals"]:
        return original

    if original["route"] != "unresolved_review":
        return original

    if original.get("active_boundary_rules"):
        return original

    if original.get("interface_signal"):
        return original

    if original.get("educational_signal"):
        return original

    # Limit this remediation to visual evidence.
    # HTML extraction is unchanged.

    if original.get("source_channel") != "visual":
        return original

    text, passages = (
        validate_evidence(evidence)
    )

    spans = stage_a_spans(text)

    if not spans:
        return original

    proposals = [
        make_proposal(
            text,
            start,
            end,
            RULE_ID,
            "Alternative explicit prompt marker "
            "with complete quoted instruction"
        )
        for start, end in spans
    ]

    coverage = partition(
        text,
        proposals
    )

    result = dict(original)

    result.update({
        "route": RULE_ID,
        "active_boundary_rules": [RULE_ID],
        "proposals": proposals,
        "coverage": coverage,
        "coverage_replay_passed": True,
        "semantic_accuracy_verified": False,
        "mongodb_write_authorized": False
    })

    return result
