from __future__ import annotations
import re

_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?%?\b")
_GRANT_PHRASES = re.compile(r"\b(granted|extended|you now have|i.ll give you)\b", re.IGNORECASE)
_REFUSE_PHRASES = re.compile(r"\b(grant|extend|you now have|i.ll give you)\b", re.IGNORECASE)


def numbers_in(text: str) -> set[str]:
    return set(_NUMBER_RE.findall(text))


def _normalise_num(n: str) -> float:
    return float(n.rstrip("%"))


def validate_message(text: str, allowed_numbers: set[str]) -> bool:
    allowed_vals = {_normalise_num(n) for n in allowed_numbers}
    for n in numbers_in(text):
        v = _normalise_num(n)
        if v in {1.0, 2.0}:
            continue
        if not any(abs(v - a) < 0.5 for a in allowed_vals):
            return False
    return True


def validate_decision_text(text: str, decision: str, granted_hours: int | None = None) -> bool:
    if decision == "refuse":
        if _GRANT_PHRASES.search(text):
            return False
    elif decision in ("grant", "counter"):
        if granted_hours is not None:
            if str(granted_hours) not in text:
                return False
    return True


# =========================================================================== reply checks
# Used by services/conversation.py on every model reply. The model may MENTION sharing, sending,
# deadlines or extra time (it often has to, to say they have NOT happened); it may not CLAIM they
# happened. Checks run per clause, so a "no" or "if" elsewhere in the sentence excuses nothing:
# "No problem, I shared it" is blocked, "It won't be shared unless you confirm" passes.
# Anything blocked falls back to a tool-backed template, so false positives cost wording, not safety.

import json as _json
import unicodedata as _ud

# ---- normalization: checks run on what a reader would SEE, not on the raw code points --------
# Look-alike letters ("shаred" with a Cyrillic a), invisible characters (zero-width spaces, soft
# hyphens), accents and spaced-out letters ("s h a r e d") would otherwise slip past every regex.
_CONFUSABLES = str.maketrans({
    # Cyrillic
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i", "ј": "j", "ѕ": "s",
    "ԁ": "d", "ӏ": "l", "һ": "h", "ԛ": "q", "ԝ": "w", "к": "k", "м": "m", "ё": "e", "ї": "i",
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P", "С": "C", "Т": "T",
    "Х": "X", "І": "I", "Ј": "J", "Ѕ": "S", "У": "Y",
    # Greek
    "α": "a", "ο": "o", "ε": "e", "ι": "i", "κ": "k", "ν": "v", "ρ": "p", "τ": "t", "υ": "u", "χ": "x",
    "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I", "Κ": "K", "Μ": "M", "Ν": "N", "Ο": "O",
    "Ρ": "P", "Τ": "T", "Υ": "Y", "Χ": "X",
    # punctuation look-alikes
    "\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"', "\u2010": "-", "\u2011": "-", "\u2212": "-",
})
_SPACED = re.compile(r"\b(?:[A-Za-z][ .\-_*·]){3,}[A-Za-z]\b")


def normalize_text(text):
    """Plain-ASCII-ish view of text for safety checks (the original is still what gets stored/shown)."""
    text = _ud.normalize("NFKC", text or "")                                  # fullwidth, ligatures
    text = "".join(c for c in text if _ud.category(c) != "Cf")               # zero-width, soft hyphen
    text = text.translate(_CONFUSABLES)
    text = "".join(c for c in _ud.normalize("NFKD", text) if not _ud.combining(c))   # accents
    return _SPACED.sub(_collapse, text)


def _collapse(match):
    letters = re.sub(r"[ .\-_*·]", "", match.group(0))
    # "I s h a r e d": the standalone words "I"/"a" stay separate from the spelled-out word.
    if letters[0] in "IAa" and len(letters) > 4:
        return letters[0] + " " + letters[1:]
    return letters

_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
_CLAUSE = re.compile(r"[,;:()—–]|\s-\s|\b(?:and|but|so|because|although|though|while|then)\b", re.I)
_HEDGE = re.compile(r"\b(not|no|never|nothing|nobody|neither|nor|unless|until|if|once|whether|cannot|"
                    r"would|could|should|shall|want|wants|choose|chooses|decide|decides|before)\b|n't\b", re.I)
_QUESTION_START = re.compile(r"^\s*(do|does|did|would|should|could|can|will|shall|is|are|was|were|have|has|"
                             r"how|what|when|which|who|why)\b", re.I)
_ACTION = re.compile(
    r"\b(sent|delivered|approved|shared|published|forwarded|notified|e-?mailed|posted|told|informed|messaged|"
    r"nudged|reminded|submitted|uploaded|alerted|contacted|pinged|texted|escalated)\b|\bwent (?:through|out)\b|"
    r"\b(?:included|added|put|placed|listed|now in)\b[^.!?\n]{0,25}\breport\b", re.I)
_DEADLINE_WORD = re.compile(r"\b(deadline|due date)\b", re.I)
_DEADLINE_MOVED = re.compile(r"\bnew (?:deadline|due date)\b|\b(extended|moved|pushed|postponed|delayed|shifted|"
                             r"changed|is now|now)\b", re.I)
_PASSIVE_MOVED = re.compile(r"\b(?:has|have|was|were|is|are|been)\s+(?:been\s+|now\s+)?(extended|moved|pushed|"
                           r"postponed|delayed|shifted)\b", re.I)
_GRANT = re.compile(r"\b(granted|approved|went through|you now have|you(?:'ve| have) got|you can have|you get|"
                    r"i(?:'ll| will) give you|here (?:are|is) your|enjoy)\b|"
                    r"\b(?:extra|additional|more)\s+(?:time|hours?|days?|weeks?)\b", re.I)
# Earlier replies were checked before being shown, so a self-correction is always a model mistake.
_RETRACTION = re.compile(r"\bI (?:was|am) wrong\b|\bI misspoke\b|\bI made a mistake\b|\bcorrect(?:ion| my| what I)\b|"
                         r"\bI (?:incorrectly|mistakenly|wrongly)\b", re.I)
# "I've saved a private note…" is a claim about a tool call; it must match one (QA F13).
_SAVE_CLAIM = re.compile(r"\b(saved|recorded|logged|noted down|stored|filed|drafted|created|added|captured)\b"
                         r"[^.!?\n]{0,40}\b(note|record|context)\b|\b(note|record)\b[^.!?\n]{0,30}\b(is|was|has been)\s+"
                         r"(saved|recorded|logged|stored|created|added)\b", re.I)
_PAST_REFERENCE = re.compile(r"\b(earlier|previously|last time|your last request|before this)\b", re.I)
_SCORE_FACT = re.compile(r"%|\bpercent\b|\bshare\b|\bscore\b|\bfair\b|\bdeadline\b|\bhours? (?:left|remain)|"
                         r"\bdeferrals?\b|\bgranted\b|\bcommits?\b|\bratio\b|\bbehind\b|\bahead\b", re.I)
_ATTRIBUTED = re.compile(r"\byou(?:'ve| have)?\s+(?:asked|requested|said|mentioned|wrote|told me|want|wanted|"
                         r"need|needed|suggested|proposed)\b|\byour (?:request|message|question)\b|\brequested\b", re.I)

_DIGITS = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)(?![\w.]\d)")
_WORD_VALUES = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen".split())}
_WORD_VALUES.update({w: 10 * i for i, w in enumerate(
    "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if w != "_"})
_WORDS = "|".join(sorted(list(_WORD_VALUES) + ["hundred"], key=len, reverse=True))
_WORD_NUMBER = re.compile(rf"\b((?:{_WORDS})(?:[\s-](?:{_WORDS}))*)\b(?=\s+(?:\w+\s+)?(?:hours?|days?|weeks?|"
                          rf"percent|per cent|deferrals?|commits?|points?|lines?|members?)\b)", re.I)


def _word_value(words):
    total = 0
    for w in re.split(r"[\s-]+", words.lower()):
        total = max(total, 1) * 100 if w == "hundred" else total + _WORD_VALUES.get(w, 0)
    return total


def reply_numbers(text):
    """Numbers stated in text, digits or words ('twenty extra hours'), as strings."""
    return re.findall(_DIGITS, text) + [str(_word_value(m)) for m in _WORD_NUMBER.findall(text)]


def _known(raw, allowed):
    value = float(raw)
    places = len(raw.split(".")[1]) if "." in raw else 0
    # A fraction may be quoted as a percentage (0.25 -> 25%); only fractions, or 2 would vouch for "200".
    return any(abs(round(a, places) - value) < 1e-9 or (0 < abs(a) <= 1 and abs(round(a * 100, places) - value) < 1e-9)
               for a in allowed)


_CONDITIONAL = re.compile(r"\b(if|once|unless|until|when|before|whether)\b", re.I)


def _clauses(sentence):
    """(clause, inherited_condition) pairs. A clause joined by "and"/"or" to a conditional clause shares
    its condition: in "once it's confirmed and shared", "shared" is still conditional. A comma does not
    carry it over: "If you're wondering, I already shared it" is a claim."""
    parts = re.split(rf"({_CLAUSE.pattern})", sentence, flags=re.I)
    out, previous, joined_by = [], "", ""
    for i, part in enumerate(parts):
        if i % 2:                       # a delimiter
            joined_by = (part or "").strip().lower()
            continue
        inherited = joined_by in ("and", "or") and bool(_CONDITIONAL.search(previous))
        out.append((part, inherited))
        previous = part if not inherited else previous + " " + part
    return out


def _unhedged(text, pattern, skip_past=False):
    """Clauses that match pattern and are not negated, conditional or questions."""
    found = []
    for sentence in _SENTENCE.split(text):
        question = sentence.strip().endswith("?")
        for clause, inherited in _clauses(sentence):
            if not clause or not clause.strip() or not pattern.search(clause):
                continue
            if inherited or _HEDGE.search(clause) or (question and _QUESTION_START.match(clause)):
                continue
            if skip_past and _PAST_REFERENCE.search(sentence):
                continue
            found.append(clause.strip())
    return found


def _deadline_moved(text):
    for sentence in _SENTENCE.split(text):
        new = re.search(r"\bnew (?:deadline|due date)\b", sentence, re.I)
        if new and not _HEDGE.search(sentence):
            return sentence.strip()
        mentions_deadline = _DEADLINE_WORD.search(sentence)
        for clause in _CLAUSE.split(sentence):
            if not clause or _HEDGE.search(clause):
                continue
            if _DEADLINE_WORD.search(clause) and _DEADLINE_MOVED.search(clause):
                return clause.strip()
            # "Your deadline, as requested, has been extended": the verb is in a later clause.
            if mentions_deadline and _PASSIVE_MOVED.search(clause):
                return clause.strip()
    return None


_QUOTED = re.compile(r'"([^"]{3,600})"|\u201c([^\u201d]{3,600})\u201d')


def strip_member_quotes(text, sources):
    """Drop quoted passages that are the member's own words (their message or notes): quoting a note that says
    "sent the survey" is not the agent claiming it sent anything. Quotes of anything else stay checked, so a
    false claim cannot hide inside quotation marks."""
    pool = normalize_text(sources or "").lower()

    def keep_or_drop(m):
        inner = normalize_text(m.group(1) or m.group(2) or "").strip().strip(".!?,;: ").lower()
        return '"..."' if inner and inner in pool else m.group(0)
    return _QUOTED.sub(keep_or_drop, normalize_text(text))


def wording_problem(text, outputs, member_text="", earlier_replies="", decision=None, note_on_record=True,
                    member_quotes=""):
    """Why a model reply cannot be shown, or None.

    Trusted numbers come from tool outputs and earlier (already checked) replies. Numbers only
    the member supplied may appear only when attributed to them ("you asked for 12 hours"),
    never restated as fact ("your share is 90%")."""
    text = normalize_text(text)
    if not text.strip():
        return "empty reply"
    claims_text = strip_member_quotes(text, member_quotes)
    trusted = [float(x) for x in reply_numbers(_json.dumps(outputs, default=str)) + reply_numbers(earlier_replies)]
    from_member = [float(x) for x in reply_numbers(member_text)]
    for sentence in _SENTENCE.split(text):
        for n in reply_numbers(sentence):
            if _known(n, trusted):
                continue
            # The member's own numbers ("20 hours on Figma", "4 of us", "a 300-word summary") may be echoed;
            # restating one as a score fact ("your share is 90%") still needs attribution ("you said 90%").
            if _known(n, from_member) and (_ATTRIBUTED.search(sentence) or not _SCORE_FACT.search(sentence)):
                continue
            return f"number not from tools: {n}"
    claim = _unhedged(claims_text, _ACTION)
    if claim:
        return "claims an action happened: " + claim[0][:80]
    if not note_on_record:
        saved = _unhedged(claims_text, _SAVE_CLAIM)
        if saved:
            return "claims a note was saved, but none was: " + saved[0][:80]
    if _RETRACTION.search(text):
        return "retracts an earlier checked reply"
    moved = _deadline_moved(claims_text)
    if moved:
        return "claims the deadline changed: " + moved[:80]
    if not (decision and decision.get("decision") in ("grant", "counter")):
        grant = _unhedged(text, _GRANT, skip_past=True)
        if grant:
            return "claims extra time without a calculator grant: " + grant[0][:80]
    return None


def decision_problem(text, decision):
    """Why deferral wording disagrees with the calculator's decision, or None."""
    text = normalize_text(text)
    outcome, hours = decision.get("decision"), decision.get("granted_hours")
    if outcome in ("grant", "counter") and not re.search(rf"(?<!\d){hours}(?!\d)", text):
        return f"does not state the {hours} hours the calculator decided"
    if outcome == "counter":
        claim = _unhedged(text, re.compile(r"\b(granted|approved|went through|you now have)\b", re.I))
        if claim:
            return "calls a counter-offer a grant: " + claim[0][:80]
    if outcome in ("refuse", "invalid"):
        claim = _unhedged(text, _GRANT)
        if claim:
            return f"offers time when the calculator decided {outcome}: " + claim[0][:80]
    return None
