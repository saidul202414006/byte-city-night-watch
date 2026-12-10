"""Deterministic spoken-English rule compiler for Night Watch.

Owner: A1 (saidul202414006).
Spec: Night_Watch_Rule_Language.pdf §1.1–1.8, §2.
"""

from __future__ import annotations

import re
from typing import Any

from night_watch.models import CompiledRule, CompiledRuleset, RuleOutcome


class CompilationError(Exception):
    """Raised when a ruleset cannot be compiled (maps to HTTP 422 COMPILATION_FAILED)."""


_OUTCOME_DECISION_RE = re.compile(
    r"\b(approve|hold|decline)(?:\s+it)?(?:\s+for\s+the\s+analysts)?\b",
    re.IGNORECASE,
)

_REASON_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\baccount\s+takeovers?\b", re.IGNORECASE), "ACCOUNT_TAKEOVER"),
    (re.compile(r"\bmule\s+activit(?:y|ies)\b", re.IGNORECASE), "MULE_ACTIVITY"),
    (re.compile(r"\bsocial[- ]engineering\s+scams?\b", re.IGNORECASE), "SOCIAL_ENGINEERING_SCAM"),
    (re.compile(r"\bcard[- ]testing\b", re.IGNORECASE), "CARD_TESTING"),
    (re.compile(r"\bdormant\s+reactivations?\b", re.IGNORECASE), "DORMANT_REACTIVATION"),
    (re.compile(r"\bno\s+fraud\s+reasons?\b", re.IGNORECASE), "NONE"),
]

_STOP_TRUE_RE = re.compile(
    r"(?:don't|do\s+not|dont)\s+check\s+(?:any\s+)?further\s+rules",
    re.IGNORECASE,
)
_STOP_FALSE_RE = re.compile(
    r"keep\s+checking\s+(?:the\s+)?(?:rest|remaining(?:\s+rules)?|further\s+rules|other\s+rules)",
    re.IGNORECASE,
)
_FREEZE_RE = re.compile(r"\bfreeze\s+the\s+account\b", re.IGNORECASE)


def _mask_quotes(text: str) -> tuple[str, list[str]]:
    """Replace double-quoted strings with __LIT_i__ placeholders."""
    literals: list[str] = []
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] == '"':
            j = i + 1
            buf: list[str] = []
            while j < n:
                ch = text[j]
                if ch == "\\" and j + 1 < n:
                    buf.append(text[j + 1])
                    j += 2
                    continue
                if ch == '"':
                    break
                buf.append(ch)
                j += 1
            if j >= n:
                raise CompilationError("Unterminated string literal")
            idx = len(literals)
            literals.append("".join(buf))
            out.append(f"__LIT_{idx}__")
            i = j + 1
        else:
            out.append(text[i])
            i += 1
    return "".join(out), literals


def _mask_parens(text: str) -> tuple[str, list[str]]:
    """Replace parenthetical explanations (...) with __PAREN_i__."""
    parens: list[str] = []
    out: list[str] = []
    depth = 0
    start = -1
    for i, ch in enumerate(text):
        if ch == "(":
            if depth == 0:
                start = i
            depth += 1
        elif ch == ")":
            if depth > 0:
                depth -= 1
                if depth == 0:
                    idx = len(parens)
                    parens.append(text[start : i + 1])
                    out.append(f"__PAREN_{idx}__")
        elif depth == 0:
            out.append(ch)
    if depth != 0:
        raise CompilationError("Unbalanced parentheses")
    return "".join(out), parens


def _extract_outcome_and_condition(masked_text: str) -> tuple[str, RuleOutcome, bool]:
    """Split a rule sentence into (condition_text, RuleOutcome, stop_bool)."""
    s = masked_text.strip()

    # Extract stop flag
    stop_match_t = _STOP_TRUE_RE.search(s)
    stop_match_f = _STOP_FALSE_RE.search(s)
    if stop_match_t and not stop_match_f:
        stop = True
    elif stop_match_f and not stop_match_t:
        stop = False
    else:
        raise CompilationError("Missing or ambiguous stop flag")

    # Extract decision
    dec_matches = list(_OUTCOME_DECISION_RE.finditer(s))
    if not dec_matches:
        raise CompilationError("Missing decision")

    # Extract reason
    reason: str | None = None
    for pat, rcode in _REASON_PATTERNS:
        if pat.search(s):
            reason = rcode
            break
    if reason is None:
        raise CompilationError("Missing reason")

    freeze = bool(_FREEZE_RE.search(s))

    # Determine whether outcome is at the start or end
    # Case 2 (Outcome first) starts directly with approve/hold/decline; otherwise Condition first.
    if not re.match(r"^(?:approve|hold|decline)\b", s, re.IGNORECASE):
        split_m = re.search(
            r"(?:,\s*then\s+|,\s+|\.\s+|\s+then\s+)(?=(?:approve|hold|decline)\b)",
            s,
            re.IGNORECASE,
        )
        if not split_m:
            raise CompilationError("Cannot locate outcome boundary in condition-first rule")
        cond_raw = s[: split_m.start()].strip()
        cond_raw = re.sub(
            r"^(?:if|when|whenever|where|for\s+(?:any\s+)?events?\s+(?:where|when))\s+",
            "",
            cond_raw,
            flags=re.IGNORECASE,
        ).strip()
        outcome_raw = s[split_m.start() :]
        dm = _OUTCOME_DECISION_RE.search(outcome_raw)
        if not dm:
            raise CompilationError("Decision not in outcome tail")
        decision = dm.group(1).upper()
    else:
        # Case 2: Outcome first, e.g. "Decline it as ... when <COND>. Once that matches, <STOP>."
        dm = dec_matches[0]
        decision = dm.group(1).upper()
        s_clean = re.sub(
            r"(?:[.,;]\s*(?:once\s+(?:that|it)\s+matches\s*,\s*|if\s+(?:that|it)\s+matches\s*,\s*)?(?:and\s+)?(?:(?:don't|do\s+not|dont)\s+check\s+(?:any\s+)?further\s+rules|keep\s+checking\s+(?:the\s+)?(?:rest|remaining(?:\s+rules)?|further\s+rules|other\s+rules))\.?)\s*$",
            "",
            s,
            flags=re.IGNORECASE,
        ).strip()
        sep_m = re.search(r"\b(?:when|whenever|if|where)\b\s+", s_clean[dm.end() :], re.IGNORECASE)
        if not sep_m:
            raise CompilationError("Cannot locate condition start in outcome-first rule")
        cond_raw = s_clean[dm.end() + sep_m.end() :].strip()

    if decision != "DECLINE":
        freeze = False

    cond_raw = cond_raw.rstrip(".,; ")
    return cond_raw, RuleOutcome(decision=decision, reason=reason, freeze=freeze), stop


_LIST_ITEM_TOKEN = (
    r"(?:(?i:the\s+number\s+)-?\d+"
    r"|(?i:the\s+string\s+)__LIT_\d+__"
    r"|__LIT_\d+__"
    r"|(?i:aged\s+60\s+or\s+(?:more|older)|60\s+or\s+(?:more|older)|60\+|18-25|26-35|36-45|46-59)"
    r"|(?i:elderly(?:\s+customers?)?|salaried(?:\s+customers?)?|students?|business(?:\s+customers?)?|expat[- ]famil(?:y|ies)|general)"
    r"|(?i:point\s+of\s+sale|online|pos|npsb|beftn|rtgs|internal|fraud|legit|true|false|null)"
    r"|(?i:mfs\s+cash-?outs?|card\s+payments?|bill\s+payments?|salary\s+credits?|incoming\s+remittances?|device\s+changes?|sim\s+swaps?|password\s+resets?|beneficiary\s+adds?|analyst\s+verdicts?|transfers?|logins?)"
    r"|-?\d+"
    r"|[A-Z][A-Z0-9_+-]*)"
)

_LIST_PREDICATE_MASK_RE = re.compile(
    r"(?i:(?:is\s+(?:one|none)\s+of(?:\s+these)?|contains\s+any\s+of(?:\s+these)?(?:\s*,\s*ignoring\s+case)?)\s*:?\s*)"
    + r"(?:"
    + _LIST_ITEM_TOKEN
    + r"(?:\s*(?:,\s*(?:(?i:and|or)\s+)?|\s+(?i:and|or)\s+)"
    + _LIST_ITEM_TOKEN
    + r")*(?:\s*,\s*(?i:ignoring\s+case))?"
    + r"|(?i:an\s+empty\s+list\s+of\s+values(?:\s*,\s*which\s+is\s+(?:never|always)\s+true)?))"
)


def _split_top_level_clauses(text: str, sep_word: str) -> list[str]:
    """Split text by top-level boolean connective ('and' or 'or') respecting nested blocks and leaf idioms."""
    # Protect leaf phrases containing 'and'/'or' before splitting
    protected = text
    masks: list[str] = []

    def _mask(m: re.Match[str]) -> str:
        idx = len(masks)
        masks.append(m.group(0))
        return f"__IDIOM_{idx}__"

    # Protect list predicates FIRST (before numeric comparison mask so "aged 60 or more" stays intact inside lists!)
    protected = _LIST_PREDICATE_MASK_RE.sub(_mask, protected)
    # Protect comparisons: "50000 Taka or more", "-5 Taka or more", "the number 0 or more", "60 minutes ago or less"
    protected = re.sub(
        r"(?<!\w)(?:the\s+number\s+)?-?\d+\s+(?:Taka\s+|minutes\s+ago\s+|times\s+|days\s+|percent\s+|%\s+)?or\s+(?:more|less|older)\b",
        _mask,
        protected,
        flags=re.IGNORECASE,
    )
    protected = re.sub(r"\bis\s+missing\s+or\s+null\b", _mask, protected, flags=re.IGNORECASE)
    # Protect event-pair and 4-kind outgoing wording in feature definitions (noun & verb forms, with/without parens)
    protected = re.sub(
        r"\b(?:a\s+)?transfers?\s*,\s*MFS\s+cash-?outs?\s*,\s*card\s+payments?\s*,?\s+or\s+bill\s+payments?\b",
        _mask,
        protected,
        flags=re.IGNORECASE,
    )
    protected = re.sub(
        r"\b(?:(?:a\s+)?transfers?|transferred|(?:made|sent)\s+(?:a\s+)?transfers?)\s+or\s+(?:(?:an?\s+)?MFS\s+cash-?outs?|cashed\s+out|(?:made\s+)?(?:an?\s+)?cash-?outs?)\b",
        _mask,
        protected,
        flags=re.IGNORECASE,
    )
    protected = re.sub(
        r"\b(?:(?:an?\s+)?MFS\s+cash-?outs?|cashed\s+out)\s+or\s+(?:(?:a\s+)?transfers?|transferred|(?:made|sent)\s+(?:a\s+)?transfers?)\b",
        _mask,
        protected,
        flags=re.IGNORECASE,
    )
    protected = re.sub(
        r"\b(?:(?:a\s+)?transfers?|transferred|(?:made|sent)\s+(?:a\s+)?transfers?)\s+or\s+(?:(?:a\s+)?logins?|logged\s+in)\b",
        _mask,
        protected,
        flags=re.IGNORECASE,
    )
    protected = re.sub(
        r"\b(?:(?:a\s+)?logins?|logged\s+in)\s+or\s+(?:(?:a\s+)?transfers?|transferred|(?:made|sent)\s+(?:a\s+)?transfers?)\b",
        _mask,
        protected,
        flags=re.IGNORECASE,
    )
    protected = re.sub(r"\bcity\s+or\s+district\b", _mask, protected, flags=re.IGNORECASE)
    protected = re.sub(r"\bonline\s+or\s+(?:at\s+a\s+)?point\s+of\s+sale\b", _mask, protected, flags=re.IGNORECASE)
    # Protect "missing or null" / "absent or null"
    protected = re.sub(r"\b(?:missing|absent)\s+or\s+null\b", _mask, protected, flags=re.IGNORECASE)

    # Also protect "on top of both of those" -> treat as ", and "
    protected = re.sub(
        r",?\s*(?:and\s+)?on\s+top\s+of\s+(?:both\s+of\s+those|all\s+of\s+those|that)\s+",
        ", and ",
        protected,
        flags=re.IGNORECASE,
    )

    # Tokenize by boolean keywords ("both", "either", "all of...", "any of...", "and", "or") at boundaries
    # Simple depth-aware scan for top-level ", and " / " and " / ", or " / " or "
    parts: list[str] = []
    cur: list[str] = []
    depth = 0
    tokens = re.split(r"(\s+|,\s*)", protected)
    i = 0
    n = len(tokens)

    # Track nested "both ... and ..." and "either ... or ..." depth
    # When we see "both" or "either", depth += 1; matching "and" / "or" at that level decrements depth!
    stack: list[str] = []

    while i < n:
        tok = tokens[i]
        low = tok.lower()
        if low in ("both", "either"):
            stack.append("and" if low == "both" else "or")
            cur.append(tok)
            i += 1
            continue

        if stack and low == stack[-1]:
            stack.pop()
            cur.append(tok)
            i += 1
            continue

        if not stack and low == sep_word:
            # Check if preceded by comma token (already in cur) and strip trailing comma/semicolon
            seg = "".join(cur).strip().rstrip(",;").strip()
            if seg:
                parts.append(seg)
            cur = []
            i += 1
            continue

        # Also handle Oxford-comma style in spoken lists: ", " when no "both/either" stack
        cur.append(tok)
        i += 1

    tail = "".join(cur).strip().rstrip(",;").strip()
    if tail:
        parts.append(tail)

    # Unmask
    restored: list[str] = []
    for p in parts:
        rp = p
        for idx, val in enumerate(masks):
            rp = rp.replace(f"__IDIOM_{idx}__", val)
        restored.append(rp)
    return restored


def _split_colon_list_items(body: str, default_sep: str) -> list[str]:
    """Split items inside 'all of these: A, B, and C' or 'three things come together: A, B, and C'."""
    # First protect leaf idioms and "both/either" blocks, then split on top-level sep OR comma
    # Use _split_top_level_clauses first on default_sep, then split chunks containing top-level ", "
    # Wait: an item like "either C or D" has no top-level comma; a list "A, B, and C" has ", " between A and B!
    chunks = _split_top_level_clauses(body, default_sep)
    items: list[str] = []
    for ch in chunks:
        # Check if ch has top-level ", " outside idioms/both/either
        sub = _split_comma_outside_idioms(ch)
        items.extend(sub)
    return [x.strip(" ,.;") for x in items if x.strip(" ,.;")]


def _split_comma_outside_idioms(text: str) -> list[str]:
    masks: list[str] = []

    def _mask(m: re.Match[str]) -> str:
        idx = len(masks)
        masks.append(m.group(0))
        return f"__CIDIOM_{idx}__"

    protected = _LIST_PREDICATE_MASK_RE.sub(_mask, text)
    # Also protect "contains any of these, ignoring case" and ", which is (never|always) true"
    protected = re.sub(r",\s*ignoring\s+case", _mask, protected, flags=re.IGNORECASE)
    protected = re.sub(r",\s*which\s+is\s+(?:never|always)\s+true\b", _mask, protected, flags=re.IGNORECASE)

    # Split on ", " or "; " outside both/either
    parts: list[str] = []
    cur: list[str] = []
    stack: list[str] = []
    tokens = re.split(r"(\s+|,\s*|;\s*)", protected)
    for tok in tokens:
        low = tok.lower()
        if low in ("both", "either"):
            stack.append("and" if low == "both" else "or")
            cur.append(tok)
        elif stack and low == stack[-1]:
            stack.pop()
            cur.append(tok)
        elif not stack and (tok.startswith(",") or tok.startswith(";")):
            seg = "".join(cur).strip()
            if seg:
                parts.append(seg)
            cur = []
        else:
            cur.append(tok)
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)

    restored: list[str] = []
    for p in parts:
        rp = p
        for idx, val in enumerate(masks):
            rp = rp.replace(f"__CIDIOM_{idx}__", val)
        restored.append(rp)
    return restored


def _parse_condition(text: str, literals: list[str], parens: list[str]) -> dict[str, Any]:
    s = text.strip(" \t\r\n.,;")
    if not s:
        raise CompilationError("Empty condition")

    # Empty list/group phrases (§1.7) — anchored at start so "it is not the case that all of an empty list..." is NOT swallowed!
    if re.fullmatch(r"(?:all|every)\s+of\s+an\s+empty\s+list\s+of\s+conditions(?:\s+are\s+met)?(?:,?\s+which\s+is\s+always\s+true)?", s, re.IGNORECASE):
        return {"all": []}
    if re.fullmatch(r"(?:any|one)\s+of\s+an\s+empty\s+list\s+of\s+conditions(?:\s+are\s+met)?(?:,?\s+which\s+is\s+never\s+true)?", s, re.IGNORECASE):
        return {"any": []}

    # Negation wrapping an explicit colon group or empty condition group
    not_colon_m = re.match(
        r"^(?:it\s+is\s+)?not\s+the\s+case\s+that\s+((?:all\s+of\s+(?:these(?:\s+are\s+true)?|the\s+following)|all\s+of|(?:two|three|four|five|six|seven|eight|\d+)\s+things(?:\s+come\s+together)?|any\s+one\s+of\s+these|any\s+of\s+(?:these|the\s+following)|at\s+least\s+one\s+of\s+these|one\s+of\s+these)\s*:.+|(?:all|every|any|one)\s+of\s+an\s+empty\s+list\s+of\s+conditions.*)$",
        s,
        re.IGNORECASE,
    )
    if not_colon_m:
        return {"not": _parse_condition(not_colon_m.group(1), literals, parens)}

    # Spoken colon group headers (§1.7):
    # "all of these: ...", "all of these are true: ...", "three things come together: ...", "any one of these: ..."
    all_hdr = re.match(
        r"^(?:all\s+of\s+(?:these(?:\s+are\s+true)?|the\s+following)|all\s+of|(?:two|three|four|five|six|seven|eight|\d+)\s+things(?:\s+come\s+together)?)\s*:\s*(.+)$",
        s,
        re.IGNORECASE,
    )
    if all_hdr:
        items = _split_colon_list_items(all_hdr.group(1), "and")
        return {"all": [_parse_condition(it, literals, parens) for it in items]}

    any_hdr = re.match(
        r"^(?:any\s+one\s+of\s+these|any\s+of\s+(?:these|the\s+following)|at\s+least\s+one\s+of\s+these|one\s+of\s+these)\s*:\s*(.+)$",
        s,
        re.IGNORECASE,
    )
    if any_hdr:
        items = _split_colon_list_items(any_hdr.group(1), "or")
        return {"any": [_parse_condition(it, literals, parens) for it in items]}

    # Check top-level "and" / "or" splits BEFORE bare negation so "it is not the case that A, and B"
    # parses as all([not(A), B]), while "it is not the case that both A and B" stays unsplit (both stack)
    # and falls through to not_m -> not(all([A, B]))!
    and_parts = _split_top_level_clauses(s, "and")
    if len(and_parts) > 1:
        try:
            return {"all": [_parse_condition(p, literals, parens) for p in and_parts]}
        except CompilationError:
            return _parse_leaf(s, literals, parens)

    or_parts = _split_top_level_clauses(s, "or")
    if len(or_parts) > 1:
        try:
            return {"any": [_parse_condition(p, literals, parens) for p in or_parts]}
        except CompilationError:
            return _parse_leaf(s, literals, parens)

    # Negation prefix (§1.7): "it is not the case that <leaf or both/either group>"
    not_m = re.match(r"^(?:it\s+is\s+)?not\s+the\s+case\s+that\s+(.+)$", s, re.IGNORECASE)
    if not_m:
        return {"not": _parse_condition(not_m.group(1), literals, parens)}

    # Whole-clause "both A and B" or "either A or B"
    both_m = re.match(r"^both\s+(.+)$", s, re.IGNORECASE)
    if both_m:
        inner_parts = _split_top_level_clauses(both_m.group(1), "and")
        if len(inner_parts) > 1:
            return {"all": [_parse_condition(p, literals, parens) for p in inner_parts]}

    either_m = re.match(r"^either\s+(.+)$", s, re.IGNORECASE)
    if either_m:
        inner_parts = _split_top_level_clauses(either_m.group(1), "or")
        if len(inner_parts) > 1:
            return {"any": [_parse_condition(p, literals, parens) for p in inner_parts]}

    # Atomic leaf!
    return _parse_leaf(s, literals, parens)


def _restore_literals(text: str, literals: list[str]) -> str:
    out = text
    for idx, val in enumerate(literals):
        out = out.replace(f"__LIT_{idx}__", f'"{val}"')
    return out


def _parse_single_value(raw: str, literals: list[str], fact_name: str) -> Any:
    """Parse a single literal value respecting §1.7 typed prefixes and enum plain words."""
    v = raw.strip(" \t\r\n.,;")
    # Explicit type prefixes (§1.7): "the number 1", "the string \"7000\""
    num_pref = re.match(r"^the\s+number\s+(-?\d+)$", v, re.IGNORECASE)
    if num_pref:
        return int(num_pref.group(1))
    str_pref = re.match(r"^the\s+string\s+__LIT_(\d+)__$", v, re.IGNORECASE)
    if str_pref:
        return literals[int(str_pref.group(1))]

    # Placeholder literal
    lit_m = re.fullmatch(r"__LIT_(\d+)__", v)
    if lit_m:
        return literals[int(lit_m.group(1))]

    low = v.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low == "null":
        return None

    # Integer with optional unit ("50000 Taka", "60 minutes ago", "2 times")
    int_m = re.match(r"^(-?\d+)(?:\s+(?:taka|minutes(?:\s+ago)?|times|days|percent|%))?$", v, re.IGNORECASE)
    if int_m:
        return int(int_m.group(1))

    # Enum plain words (§1.7)
    enum_val = _match_enum_plain_word(low, fact_name)
    if enum_val is not None:
        return enum_val

    # Single bare uppercase token (e.g. NPSB, ONLINE, POS, FRAUD, LEGIT, SALARIED)
    if re.fullmatch(r"[A-Z0-9_+-]+", v):
        return v

    raise CompilationError(f"Unrecognized value: {_restore_literals(v, literals)}")


def _match_enum_plain_word(low: str, fact_name: str) -> str | None:
    if "rail" in fact_name or fact_name == "event.rail":
        for r in ("npsb", "beftn", "rtgs", "internal"):
            if r in low:
                return r.upper()
    if "segment" in fact_name:
        if "elderly" in low:
            return "ELDERLY"
        if "salaried" in low:
            return "SALARIED"
        if "student" in low:
            return "STUDENT"
        if "business" in low:
            return "BUSINESS"
        if "expat" in low:
            return "EXPAT_FAMILY"
        if "general" in low:
            return "GENERAL"
    if "age_band" in fact_name:
        if "60 or more" in low or "60+" in low or "60 or older" in low:
            return "60+"
        for band in ("18-25", "26-35", "36-45", "46-59"):
            if band in low:
                return band
    if "entry_mode" in fact_name:
        if "online" in low:
            return "ONLINE"
        if "pos" in low or "point of sale" in low:
            return "POS"
    if "verdict" in fact_name:
        if "fraud" in low:
            return "FRAUD"
        if "legit" in low:
            return "LEGIT"
    if fact_name == "event.type":
        return _match_event_type_word(low)
    return None


def _match_event_type_word(low: str) -> str | None:
    mapping = [
        ("mfs cash-out", "MFS_CASHOUT"),
        ("mfs cashout", "MFS_CASHOUT"),
        ("card payment", "CARD_TXN"),
        ("bill payment", "BILL_PAY"),
        ("salary credit", "SALARY_CREDIT"),
        ("incoming remittance", "REMITTANCE_IN"),
        ("device change", "DEVICE_CHANGE"),
        ("sim swap", "SIM_SWAP"),
        ("password reset", "PASSWORD_RESET"),
        ("beneficiary add", "BENEFICIARY_ADD"),
        ("analyst verdict", "ANALYST_VERDICT"),
        ("transfer", "TRANSFER"),
        ("login", "LOGIN"),
    ]
    for phrase, code in mapping:
        if phrase in low:
            return code
    return None


def _parse_value_list(raw_list: str, literals: list[str], fact_name: str) -> list[Any]:
    v = raw_list.strip(" \t\r\n.,;")
    v = re.sub(r"(?:,\s*)?which\s+is\s+(?:never|always)\s+true\s*$", "", v, flags=re.IGNORECASE).strip(" \t\r\n.,;")
    v = re.sub(r"(?:,\s*)?ignoring\s+case\s*$", "", v, flags=re.IGNORECASE).strip(" \t\r\n.,;")
    if re.search(r"an\s+empty\s+list\s+of\s+values", v, re.IGNORECASE):
        return []
    # Protect "aged 60 or more" / "60 or older" before splitting on " or "
    v = re.sub(r"\b(?:aged\s+)?60\s+or\s+(?:more|older)\b", "60+", v, flags=re.IGNORECASE)
    # Split on ", " or " or " or " and "
    raw_items = re.split(r"\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+", v)
    out: list[Any] = []
    for item in raw_items:
        it = item.strip(" \t\r\n.,;")
        if not it:
            continue
        out.append(_parse_single_value(it, literals, fact_name))
    return out


# Feature & Fact matching rules (Keyword Table §2)
# Order matters: more specific patterns first!
_WINDOW_PATTERNS: list[tuple[re.Pattern[str], str, set[int]]] = [
    (
        re.compile(r"failed\s+to\s+log\s*in.*?\b(\d+)\s+minutes\s+before", re.IGNORECASE),
        "f.failed_logins_{N}m",
        {20, 30, 45, 60},
    ),
    (
        re.compile(r"failed\s+logins?.*?\b(\d+)\s+minutes\s+before", re.IGNORECASE),
        "f.failed_logins_{N}m",
        {20, 30, 45, 60},
    ),
    (
        re.compile(r"(?:sent|made|number\s+of)\s+.*?\boutgoing\s+payments?.*?\b(\d+)\s+minutes\s+before", re.IGNORECASE),
        "f.out_count_{N}m",
        {10, 15, 20, 25, 30},
    ),
    (
        re.compile(r"total\s+(?:amount|sum).*?\boutgoing\s+payments?.*?\b(\d+)\s+minutes\s+before", re.IGNORECASE),
        "f.out_sum_{N}m",
        {15, 30, 60, 90},
    ),
    (
        re.compile(r"sum\s+of\s+.*?\boutgoing\s+payments?.*?\b(\d+)\s+minutes\s+before", re.IGNORECASE),
        "f.out_sum_{N}m",
        {15, 30, 60, 90},
    ),
]


def _resolve_fact_from_clause(clause: str, parens: list[str]) -> str:
    """Map the natural-language subject phrase to a Keyword Table entry or '__undefined__'."""
    # Strip parentheticals (like "(transfers, MFS cash-outs, card payments or bill payments)")
    # so their example words do not trigger single-type feature branches,
    # while keeping full_low for inclusivity hints like "(the current event also counts)".
    low = re.sub(r"__PAREN_\d+__", "", clause).lower()
    full_str = clause
    for idx, p in enumerate(parens):
        full_str = full_str.replace(f"__PAREN_{idx}__", p)
    full_low = full_str.lower()

    # Unknown aggregates must remain missing, rather than falling through to a
    # word such as "amount" or a known count with a different meaning.
    window_match = re.search(r"\b(\d+)\s+minutes\s+before\b", low)
    window = int(window_match.group(1)) if window_match else None
    aggregate = bool(re.search(r"\b(?:number|count|sum|total|largest|maximum|highest|max)\b", low))
    maximum = bool(re.search(r"\b(?:largest|maximum|highest|max)\b", low))
    summed = bool(re.search(r"\b(?:sum|total)\b", low))
    if window is not None and aggregate:
        outgoing = "outgoing payment" in low or all(
            phrase in low for phrase in ("transfer", "cash-out", "card payment", "bill payment")
        )
        if outgoing and maximum:
            return "__undefined__"
        if not outgoing and "card payment" in low and summed:
            return "__undefined__"
        if "same device" in low or "this device" in low:
            threshold = re.search(r"\b(?:at\s+least|no\s+less\s+than)\s+(\d+)", low)
            if ("transfer" in low and "cash-out" in low and threshold
                    and int(threshold.group(1)) != 10000):
                return "__undefined__"
        if maximum and "transfer" in low and not outgoing and window != 60:
            return "__undefined__"

    # Built-in time-since facts
    if ("sim" in low and "swap" in low) and ("minutes" in low or "ago" in low):
        return "f.mins_since_sim_swap"
    if "device change" in low and ("minutes" in low or "ago" in low or "since" in low):
        return "f.mins_since_device_change"
    if "password reset" in low and ("minutes" in low or "ago" in low or "since" in low):
        return "f.mins_since_reset"
    if ("failed login" in low or "failed to log in" in low) and ("since" in low or "ago" in low) and "times" not in low and "number" not in low:
        return "f.mins_since_fail"
    if ("successful login" in low or "logged in" in low) and ("since" in low or "ago" in low):
        return "f.mins_since_login"
    if "outgoing payment" in low and ("since" in low or "ago" in low) and not re.search(r"\b\d+\s+minutes\s+before\b", low):
        return "f.mins_since_out"
    if "beneficiary" in low and ("minutes" in low or "since" in low):
        return "counterparty.mins_since_beneficiary_add"

    # Outgoing payment aggregates (must precede card/MFS/bill checks!)
    has_4_out_kinds = (
        "outgoing payment" in low
        or ("transfer" in low and "cash-out" in low and "card payment" in low and "bill payment" in low)
    )
    if has_4_out_kinds and ("since" in low or "ago" in low) and not re.search(r"\b\d+\s+minutes\s+before\b", low):
        return "f.mins_since_out"
    if has_4_out_kinds:
        m = re.search(r"\b(\d+)\s+minutes\b", low)
        w = int(m.group(1)) if m else None
        if "sum" in low or "total" in low:
            is_inc = (
                "including" in full_low
                or "also counts" in full_low
                or ("current event" in full_low and "does not" not in full_low and "not count" not in full_low)
            )
            if w == 30 and is_inc:
                return "f.out_sum_30m_inc"
            if w in (15, 30, 60, 90):
                return f"f.out_sum_{w}m"
            return "__undefined__"
        if w == 60:
            return "f.out_cnt_60m"
        if w in (10, 15, 20, 25, 30):
            return f"f.out_count_{w}m"
        if w is not None:
            return "__undefined__"

    # Parameterized features & special window features
    if "failed" in low and ("log in" in low or "login" in low):
        if "same device" in low or "this device" in low:
            m = re.search(r"\b(\d+)\s+minutes\b", low)
            if m and int(m.group(1)) == 30:
                return "f.dev_fail_30m"
            return "__undefined__"
        m = re.search(r"\b(\d+)\s+minutes\b", low)
        if m:
            w = int(m.group(1))
            if w == 25:
                return "f.failed_25m"
            if w in (20, 30, 45, 60):
                return f"f.failed_logins_{w}m"
            return "__undefined__"

    # Card features
    if "card payment" in low or "same card" in low:
        m = re.search(r"\b(\d+)\s+minutes\b", low)
        w = int(m.group(1)) if m else None
        if ("largest" in low or "maximum" in low or "highest" in low or "max" in low) and w in (30, 120):
            return f"f.card_max_{w}m"
        if (
            "at most 100" in low
            or "no more than 100" in low
            or bool(re.search(r"\b100(?:\s+taka)?\s+or\s+less\b", low))
            or "small" in low
        ) and w == 10:
            return "f.small_card_10m"
        if w == 5:
            return "f.card_cnt_5m"
        if w == 10:
            return "f.card_count_10m"
        if w == 15:
            return "f.card_txn_15m"
        if w == 30:
            return "f.card_30m"
        if w is not None:
            return "__undefined__"

    # MFS cash-out features
    if "mfs cash-out" in low or "mfs cashout" in low or "agent" in low:
        m = re.search(r"\b(\d+)\s+minutes\b", low)
        w = int(m.group(1)) if m else None
        if ("different" in low or "distinct" in low) and "agent" in low and w == 90:
            return "f.agents_90m"
        if ("largest" in low or "maximum" in low or "highest" in low or "max" in low) and w == 45:
            return "f.cash_max_45m"
        if ("same customer" in low or "this customer" in low) and w == 60:
            return "f.cash_count_60m"
        if ("same account" in low or "this account" in low or "account" in low) and "customer" not in low and w == 10:
            return "f.cashouts_10m"
        if ("same device" in low or "this device" in low) and "10000" in low and w == 60:
            return "f.dev_big_60m"

    # Bill pay feature
    if "bill payment" in low and "outgoing" not in low:
        m = re.search(r"\b(\d+)\s+minutes\b", low)
        if m and int(m.group(1)) == 20:
            return "f.bills_20m"
        if m:
            return "__undefined__"

    # Transfer-specific features
    if ("different" in low or "distinct" in low) and ("sender" in low or "account" in low or "payer" in low) and ("payee" in low or "counterparty" in low):
        m = re.search(r"\b(\d+)\s+minutes\b", low)
        w = int(m.group(1)) if m else None
        if w == 15:
            return "f.senders_15m"
        if w == 30:
            return "f.cp_senders_30m"
        if w == 60:
            is_inc = ("current event" in full_low and "does not" not in full_low and "not count" not in full_low) or "including this" in full_low or "also counts" in full_low
            if is_inc:
                return "f.senders_to_cp_60m"
            return "f.payers_60m"
        if w is not None:
            return "__undefined__"

    if ("different" in low or "distinct" in low) and ("customer" in low or "people" in low) and "device" in low:
        m = re.search(r"\b(\d+)\s+minutes\b", low)
        if m and int(m.group(1)) == 60:
            if re.search(r"\b(?:different|distinct)\s+(?:values\s+of\s+)?(?:event\.)?(?:customer|people)", low):
                return "f.dev_people_60m"
            if re.search(r"\b(?:different|distinct)\s+(?:values\s+of\s+)?(?:event\.)?device", low):
                return "f.devices_60m"
            if "same device" in low or "this device" in low:
                return "f.dev_people_60m"
            return "f.devices_60m"

    if "10000" in low and ("device" in low) and ("60" in low):
        return "f.dev_big_60m"
    if ("sum" in low or "total" in low) and "customer" in low and "60" in low and ("login" in low or "logged in" in low or "transfer" in low):
        return "f.cust_amt_60m"
    if summed and ("never paid" in low or "never been paid" in low or "first_seen" in low or "new payee" in low):
        if window != 90:
            return "__undefined__"
        return "f.out_new_sum_90m"
    if maximum and "transfer" in low and window == 60:
        return "f.tr_max_60m"

    # Latest earlier string features
    if "latest" in low or "last" in low or "previous" in low or "most recent" in low:
        if "memo" in low:
            if "cash-out" in low or "cashout" in low or "outgoing" in low:
                return "f.last_out_memo"
            return "f.last_memo"
        if "reset" in low and "method" in low:
            return "f.last_reset_method"
        if "new device" in low or ("device" in low and "device change" in low):
            return "f.new_device"

    # Remaining Built-in facts
    if "available balance" in low or "could still spend" in low or "account's balance" in low or "account balance" in low:
        return "account.balance"
    if "dhaka" in low and "hour" in low:
        return "txn.hour"
    if "home_geo" in low or "home" in low:
        is_derived_home_bool = (
            "whether" in low
            or "same as" in low
            or "matches" in low
            or "match " in low
            or "made from" in low
            or "made in" in low
            or "from their home" in low
            or "from the customer's home" in low
            or "at their home" in low
            or "at the customer's home" in low
            or ("event" in low and ("geo" in low or "location" in low or "place" in low or "city" in low or "district" in low))
            or ("transaction" in low and ("geo" in low or "location" in low or "place" in low or "city" in low or "district" in low or "from" in low or "at" in low))
        )
        if is_derived_home_bool:
            return "txn.geo_is_home"
        if (
            "__lit_" in low
            or "is one of" in low
            or "is none of" in low
            or "contains any" in low
            or "is not equal" in low
            or "is equal" in low
            or "equals" in low
            or "something other" in low
            or "is missing" in low
        ):
            return "event.customer.home_geo"
        return "txn.geo_is_home"
    if "percentage" in low or "percent of" in low or "pct" in low or ("monthly" in low and "average" in low and "percentage" in low):
        return "txn.amount_pct_of_monthly_avg"
    if "never paid before" in low or "whether the payee is new" in low or "payee is new" in low:
        return "counterparty.is_new"
    if "confirmed" in low and "fraudster" in low:
        return "counterparty.confirmed_fraud"
    if ("days ago" in low or "how many days" in low or "days since" in low) and "first paid" in low:
        return "counterparty.first_seen_days"

    # Event fields (event.<path>)
    if "event type" in low or "kind of event" in low:
        return "event.type"
    if "average monthly outgoing" in low or "monthly average outgoing" in low:
        return "event.customer.avg_monthly_out"
    if "account age" in low or ("opened" in low and "days" in low):
        return "event.customer.account_age_days"
    if "last active" in low or ("days" in low and "last activity" in low):
        return "event.customer.last_active_days"
    if "segment" in low or re.search(r"\b(?:elderly|salaried|students?|business|expat[- ]famil(?:y|ies))\b", low):
        return "event.customer.segment"
    if "age band" in low or "age group" in low or re.search(r"\b(?:aged\s+(?:18-25|26-35|36-45|46-59|60)|18-25|26-35|36-45|46-59|60\+)\b", low):
        return "event.customer.age_band"
    if "home city" in low or "home district" in low or "usual city" in low:
        return "event.customer.home_geo"
    if "customer's id" in low or "customer id" in low or "customer identifier" in low:
        return "event.customer.id"
    if "amount" in low:
        return "event.amount"
    if (
        "rail" in low
        or "sent by" in low
        or "sent over" in low
        or "sent via" in low
        or re.search(r"\b(?:npsb|beftn|rtgs)\b", low)
        or "internal transfer" in low
        or "transfer is internal" in low
    ):
        return "event.rail"
    if "memo" in low:
        return "event.memo"
    if "payee's bank" in low or "payee bank" in low or "counterparty bank" in low:
        return "event.counterparty.bank"
    if "payee's name" in low or "payee name" in low or "counterparty name" in low:
        return "event.counterparty.name"
    if "payee's account" in low or "payee account" in low or "counterparty account" in low:
        return "event.counterparty.account_id"
    if "first paid" in low or "first seen" in low:
        return "event.counterparty.first_seen"
    if "merchant's category" in low or "merchant category" in low or "what the merchant sells" in low:
        return "event.merchant.category"
    if "merchant's country" in low or "merchant country" in low:
        return "event.merchant.country"
    if "merchant" in low:
        return "event.merchant.id"
    if (
        "entry mode" in low
        or "how the card was used" in low
        or "point of sale" in low
        or re.search(r"\b(?:used|paid)\s+(?:online|at\s+pos)\b", low)
        or ("card" in low and re.search(r"\b(?:online|pos)\b", low))
    ):
        return "event.entry_mode"
    if "card used" in low or ("card" in low and ("id" in low or "the card" in low)):
        return "event.card_id"
    if "biller" in low or "kind of bill" in low:
        return "event.biller_category"
    if "agent" in low:
        return "event.agent_id"
    if "source country" in low or "remittance came from" in low or ("country" in low and "remittance" in low):
        return "event.source_country"
    if ("salary" in low and ("paid" in low or "source" in low or "who" in low)) or "event source" in low:
        return "event.source"
    if "reset method" in low or "how the password was reset" in low:
        return "event.method"
    if "old device" in low or "device before" in low:
        return "event.old_device_id"
    if "new device" in low or "device after" in low:
        return "event.new_device_id"
    if "device" in low:
        return "event.device_id"
    if "city or district" in low or "place" in low or "location" in low or "geo" in low:
        return "event.geo"
    if "beneficiary" in low and "bank" in low:
        return "event.beneficiary.bank"
    if "beneficiary" in low and "name" in low:
        return "event.beneficiary.name"
    if "beneficiary" in low and "account" in low:
        return "event.beneficiary.account_id"
    if "login worked" in low or "login succeeded" in low or "whether the login" in low:
        return "event.success"
    if "ref_seq" in low or "reference seq" in low or (("seq" in low or "sequence" in low) and ("verdict" in low or "earlier event" in low)):
        return "event.ref_seq"
    if "verdict" in low:
        return "event.verdict"
    if (
        "account id" in low
        or "customer's account" in low
        or "customer's own account" in low
        or "own account" in low
        or "source account" in low
    ):
        return "event.account_id"
    if "the customer" in low and ("equals" in low or "is equal" in low or "is one of" in low or "is none of" in low or "is not equal" in low):
        return "event.customer.id"
    if _match_event_type_word(low) is not None and re.search(
        r"\b(?:it's|it\s+is|this\s+is|(?:the|this)\s+event\s+is)\b",
        low,
    ):
        return "event.type"

    return "__undefined__"


def _parse_leaf(clause: str, literals: list[str], parens: list[str]) -> dict[str, Any]:
    s = clause.strip(" \t\r\n.,;")
    fact = _resolve_fact_from_clause(s, parens)

    # Strip internal feature filter clauses ("whose amount is at least 10000" / "whose amount is 100 Taka or less")
    # so they do not hijack the outer leaf predicate (e.g., "equals 0" or "is less than 2")!
    s_pred = s
    if fact in ("f.dev_big_60m", "f.small_card_10m"):
        s_pred = re.sub(
            r"\b(?:whose|with(?:\s+an?)?)\s+(?:event\.)?amount\s+(?:is\s+|of\s+)?(?:(?:at\s+least|at\s+most|no\s+more\s+than)\s+\d+(?:\s+taka)?|\d+(?:\s+taka)?\s+or\s+(?:more|less))",
            "",
            s_pred,
            flags=re.IGNORECASE,
        ).strip()

    # 1. is_missing
    if re.search(r"\bis\s+(?:missing\s+or\s+null|missing|null)\s*$", s_pred, re.IGNORECASE):
        return {"fact": fact, "op": "is_missing", "value": None}

    # 2. contains_any
    ca_m = re.search(
        r"\bcontains\s+any\s+of(?:\s+these)?(?:\s*,\s*ignoring\s+case)?\s*:?\s*(.+)$",
        s_pred,
        re.IGNORECASE,
    )
    if ca_m:
        vals = _parse_value_list(ca_m.group(1), literals, fact)
        return {"fact": fact, "op": "contains_any", "value": [str(x) for x in vals]}

    # 3. not_in
    nin_m = re.search(
        r"\bis\s+none\s+of(?:\s+these)?\s*:?\s*(.+)$",
        s_pred,
        re.IGNORECASE,
    )
    if nin_m:
        vals = _parse_value_list(nin_m.group(1), literals, fact)
        return {"fact": fact, "op": "not_in", "value": vals}

    # 4. in
    in_m = re.search(
        r"\b(?:is\s+)?one\s+of(?:\s+these)?\s*:?\s*(.+)$",
        s_pred,
        re.IGNORECASE,
    )
    if in_m:
        # Handle "one of an empty list of values, which is never true"
        raw_rest = re.sub(r",\s*which\s+is\s+(?:never|always)\s+true\s*$", "", in_m.group(1), flags=re.IGNORECASE)
        vals = _parse_value_list(raw_rest, literals, fact)
        return {"fact": fact, "op": "in", "value": vals}

    # 5. neq
    neq_m = re.search(
        r"\b(?:is\s+not\s+equal\s+to|is\s+something\s+other\s+than|does\s+not\s+equal)\s+(.+)$",
        s_pred,
        re.IGNORECASE,
    )
    if neq_m:
        val = _parse_single_value(neq_m.group(1), literals, fact)
        return {"fact": fact, "op": "neq", "value": val}

    # Age band enum shortcut ("aged 60 or more" -> eq "60+", before numeric gte!)
    if fact == "event.customer.age_band" and not re.search(r"\bthe\s+number\b", s_pred, re.IGNORECASE) and re.search(r"\b(?:aged\s+)?60\s+or\s+(?:more|older)\b|\b60\+", s_pred, re.IGNORECASE):
        return {"fact": fact, "op": "eq", "value": "60+"}

    # 6. Numeric comparisons (§1.7 exact words, supporting negative ints via (?<!\w) and optional "the number X" prefix)
    # "X or more" / "at least X" -> gte
    gte_m1 = re.search(
        r"(?<!\w)(?:the\s+number\s+)?(-?\d+)\s+(?:Taka\s+|minutes\s+ago\s+|times\s+|days\s+|percent\s+|%\s+)?or\s+more\b",
        s_pred,
        re.IGNORECASE,
    )
    if gte_m1:
        return {"fact": fact, "op": "gte", "value": int(gte_m1.group(1))}
    gte_m2 = re.search(r"\bat\s+least\s+(?:the\s+number\s+)?(-?\d+)\b", s_pred, re.IGNORECASE)
    if gte_m2:
        return {"fact": fact, "op": "gte", "value": int(gte_m2.group(1))}

    # "X or less" / "no more than X" -> lte
    lte_m1 = re.search(
        r"(?<!\w)(?:the\s+number\s+)?(-?\d+)\s+(?:Taka\s+|minutes\s+ago\s+|times\s+|days\s+|percent\s+|%\s+)?or\s+less\b",
        s_pred,
        re.IGNORECASE,
    )
    if lte_m1:
        return {"fact": fact, "op": "lte", "value": int(lte_m1.group(1))}
    lte_m2 = re.search(
        r"\b(?:no\s+more\s+than|at\s+most)\s+(?:the\s+number\s+)?(-?\d+)\b",
        s_pred,
        re.IGNORECASE,
    )
    if lte_m2:
        return {"fact": fact, "op": "lte", "value": int(lte_m2.group(1))}

    # "more than X" -> gt
    gt_m = re.search(r"\b(?:more|greater)\s+than\s+(?:the\s+number\s+)?(-?\d+)\b", s_pred, re.IGNORECASE)
    if gt_m:
        return {"fact": fact, "op": "gt", "value": int(gt_m.group(1))}

    # "less than X" -> lt
    lt_m = re.search(r"\b(?:less|fewer)\s+than\s+(?:the\s+number\s+)?(-?\d+)\b", s_pred, re.IGNORECASE)
    if lt_m:
        return {"fact": fact, "op": "lt", "value": int(lt_m.group(1))}

    # 7. Explicit eq ("equals X", "is equal to X" checked before bare "is"/"was")
    eq_m = re.search(r"\b(?:is\s+equal\s+to|equals)\s+(.+)$", s_pred, re.IGNORECASE)
    if eq_m:
        rhs = eq_m.group(1).strip()
        val = _parse_single_value(rhs, literals, fact)
        return {"fact": fact, "op": "eq", "value": val}

    eq_m = re.search(r"\b(?:is|was)\s+(.+)$", s_pred, re.IGNORECASE)
    if eq_m:
        rhs = eq_m.group(1).strip()
        low_s = s_pred.lower()
        if fact == "counterparty.is_new" and ("never paid before" in low_s or "payee is new" in low_s) and not re.search(r"^(?:true|false|the\s+number|the\s+string)\b", rhs, re.IGNORECASE):
            return {"fact": fact, "op": "eq", "value": True}
        if fact == "counterparty.confirmed_fraud" and "confirmed" in low_s and "fraudster" in low_s and not re.search(r"^(?:true|false|the\s+number|the\s+string)\b", rhs, re.IGNORECASE):
            return {"fact": fact, "op": "eq", "value": True}
        if fact == "txn.geo_is_home" and "home" in low_s and not re.search(r"\b(?:true|false|the\s+number|the\s+string)\b", rhs, re.IGNORECASE):
            return {"fact": fact, "op": "eq", "value": True}
        val = _parse_single_value(rhs, literals, fact)
        return {"fact": fact, "op": "eq", "value": val}

    # 8. Boolean / enum shorthand leaves (e.g. "sent by RTGS", "elderly customer", "it's a transfer to a payee...")
    low_s = s.lower()
    if fact == "counterparty.is_new":
        return {"fact": fact, "op": "eq", "value": True}
    if fact == "counterparty.confirmed_fraud":
        return {"fact": fact, "op": "eq", "value": True}
    if fact == "txn.geo_is_home":
        return {"fact": fact, "op": "eq", "value": True}
    if fact == "event.success":
        if "fail" in low_s:
            return {"fact": fact, "op": "eq", "value": False}
        return {"fact": fact, "op": "eq", "value": True}
    if fact == "event.rail":
        ev = _match_enum_plain_word(low_s, fact)
        if ev:
            return {"fact": fact, "op": "eq", "value": ev}
    if fact == "event.customer.segment":
        ev = _match_enum_plain_word(low_s, fact)
        if ev:
            return {"fact": fact, "op": "eq", "value": ev}
    if fact == "event.customer.age_band":
        ev = _match_enum_plain_word(low_s, fact)
        if ev:
            return {"fact": fact, "op": "eq", "value": ev}
    if fact == "event.entry_mode":
        ev = _match_enum_plain_word(low_s, fact)
        if ev:
            return {"fact": fact, "op": "eq", "value": ev}
    if fact == "event.type":
        ev = _match_enum_plain_word(low_s, fact)
        if ev:
            return {"fact": fact, "op": "eq", "value": ev}
    if fact == "__undefined__":
        # Check if clause mentions an event type like "it's a transfer" without counterparty
        ev = _match_event_type_word(low_s)
        if ev and ("it's a" in low_s or "it is a" in low_s or "the event is" in low_s):
            return {"fact": "event.type", "op": "eq", "value": ev}

    raise CompilationError(f"Cannot parse leaf clause: {_restore_literals(s, literals)}")


def compile_rule_text(rule_id: str, priority: int, enabled: bool, text: str) -> CompiledRule:
    """Compile a single English rule dict into a CompiledRule."""
    masked, literals = _mask_quotes(text)
    # Normalize grammar punctuation only; quoted data stays byte-for-byte intact.
    masked = masked.replace("’", "'").replace("‘", "'")
    masked, parens = _mask_parens(masked)
    cond_raw, outcome, stop = _extract_outcome_and_condition(masked)
    when = _parse_condition(cond_raw, literals, parens)
    return CompiledRule(
        id=rule_id,
        priority=priority,
        enabled=enabled,
        when=when,
        then=outcome,
        stop=stop,
    )


def compile_ruleset(ruleset_dict: dict[str, Any]) -> CompiledRuleset:
    """Compile an entire ruleset dict; raises CompilationError on any enabled-rule failure."""
    version = ruleset_dict["version"]
    default = ruleset_dict["default"]
    compiled_rules: list[CompiledRule] = []
    for r in ruleset_dict["rules"]:
        if not r["enabled"]:
            # Rule Language §1.2: "false: the rule is skipped completely."
            compiled_rules.append(
                CompiledRule(
                    id=r["id"],
                    priority=r["priority"],
                    enabled=False,
                    when={"all": []},
                    then=RuleOutcome(
                        decision=default["decision"],
                        reason=default["reason"],
                        freeze=False,
                    ),
                    stop=False,
                )
            )
            continue
        compiled_rules.append(
            compile_rule_text(
                rule_id=r["id"],
                priority=r["priority"],
                enabled=True,
                text=r["text"],
            )
        )
    return CompiledRuleset(
        version=version,
        default_decision=default["decision"],
        default_reason=default["reason"],
        rules=compiled_rules,
    )
