"""Recognize pasted report text. The model locates text; it never rewrites the paste."""
import re
from difflib import SequenceMatcher


def pasted_text(feedback, original):
    # A newline separates a pasted block from its command. For a single-line
    # paste remove just the final command separator; retain internal whitespace.
    match = re.fullmatch(r'(.*?)(?:\n[ \t]*)+change\s*', feedback, re.DOTALL)
    if not match:
        match = re.fullmatch(r'(.*) change\s*', feedback, re.DOTALL)
    if not match:
        return None
    body = match[1]
    # Telegram's transport label is not part of the forecast report itself.
    body = re.sub(r'^(?:TEST )?DRAFT \d{4}-\d{2}-\d{2} v\d+ \(\d+/\d+\)\n\n', '', body)
    first = body.split('\n')[0]
    label = re.sub(r'[*_]', '', first).strip()
    if re.match(r'^(?:Forecast date:|[1-3]️?⃣\s*(?:BEGINNER|INTERMEDIATE|ADVANCED)|'
                r'(?:BEGINNER|INTERMEDIATE-ADVANCED|INTERMEDIATE|ADVANCED|CAUTIONS)\s*$|[📆🟢🟡🔵📍🌊⚠️])', label):
        return body
    # Single/multiline copied windows and cautions, including changed numbers.
    # Instruction-like prose continues through the existing natural-language path.
    if re.match(r'^(?:All day|No qualifying|\d{1,2}(?::\d{2})?\s*(?:AM|PM|am|pm|[–-])|- )', first):
        return body
    if any(first == line for line in original.split('\n') if line.strip()):
        return body
    return None


def complete_report(paste, original):
    if not re.match(r'^\*{0,2}(?:Forecast date:|📆)', paste):
        return False
    # A pasted header or first chunk must not silently delete the other sections.
    sections = ('BEGINNER', 'INTERMEDIATE', 'ADVANCED', 'CAUTIONS')
    return all(section in paste for section in sections if section in original)


def ambiguous_single_line(paste, indexed):
    if '\n' in paste:
        return False
    scores = [(SequenceMatcher(None, paste, row['text']).ratio(), row['text'])
              for row in indexed.values() if row['text'].strip()]
    if not scores:
        return False
    best = max(score for score, _ in scores)
    # Repeated identical source lines in different sections cannot be resolved
    # from an edited version of that line alone.
    best_lines = [line for score, line in scores if score == best and score >= 0.55]
    return len(best_lines) > 1
