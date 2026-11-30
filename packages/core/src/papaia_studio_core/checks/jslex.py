"""A small JavaScript lexer that separates code, strings and comments.

Pattern checks on raw text are either too noisy (``eval`` inside a comment or
a licence header) or too easy to evade (``window["ev" + "al"]`` aside, plain
``window["eval"]`` hides from a code-only regex). The lexer produces two views
of the source with identical length and line structure:

* ``code``: comments, string contents, template text and regex literals are
  replaced by spaces (quotes and newlines are kept);
* ``code_and_strings``: only comments are blanked.

It also collects the string literal values (with their offsets) so that URL,
blob and secret checks can look at strings only.

The lexer is deliberately forgiving: unterminated literals end at the end of
the input instead of raising, because the goal is detection, not parsing.
Regex literals are told apart from division by the previous significant
token, which is the standard heuristic and correct for real-world code.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["JsSource", "lex"]

_REGEX_PRECEDING_KEYWORDS = frozenset(
    {
        "return",
        "typeof",
        "instanceof",
        "in",
        "of",
        "new",
        "delete",
        "void",
        "throw",
        "case",
        "do",
        "else",
        "yield",
        "await",
    }
)
_REGEX_PRECEDING_PUNCT = frozenset("(,=:[!&|?{};+-*%<>~^")


@dataclass(frozen=True, slots=True)
class JsSource:
    """Lexed views of one JavaScript source."""

    code: str
    code_and_strings: str
    strings: tuple[tuple[int, str], ...]

    def line_of(self, offset: int) -> int:
        """1-based line number of a character offset."""
        return self.code.count("\n", 0, offset) + 1


def _blank(text: str) -> str:
    return "".join("\n" if ch == "\n" else " " for ch in text)


def _regex_allowed(last_char: str, last_word: str) -> bool:
    """Whether a ``/`` after the given previous significant token starts a regex."""
    if not last_char:
        return True
    if last_char in _REGEX_PRECEDING_PUNCT:
        return True
    if last_char.isalnum() or last_char in "_$":
        return last_word in _REGEX_PRECEDING_KEYWORDS
    return False


def lex(source: str) -> JsSource:  # noqa: PLR0912, PLR0915 - a lexer is one state machine
    """Lex ``source`` into code/string views."""
    code: list[str] = []
    mixed: list[str] = []
    strings: list[tuple[int, str]] = []
    # Stack of brace depths at which an enclosing template literal resumes.
    template_stack: list[int] = []
    brace_depth = 0
    i = 0
    n = len(source)
    # Previous significant token, for the regex-vs-division decision.
    last = {"char": "", "word": "", "space": ""}

    def emit(text: str, *, keep_in_code: bool, keep_in_mixed: bool, operand: bool = False) -> None:
        code.append(text if keep_in_code else _blank(text))
        mixed.append(text if keep_in_mixed else _blank(text))
        if operand:
            # String, template or regex literal: a following '/' divides.
            last.update(char=")", word="", space="")
        elif keep_in_code and text:
            if text.isspace():
                last["space"] = "1"
                return
            tail = text[-1]
            if len(text) == 1 and (tail.isalnum() or tail in "_$"):
                joined = last["char"] and (last["char"].isalnum() or last["char"] in "_$")
                word = last["word"] + tail if joined and not last["space"] else tail
                last.update(char=tail, word=word, space="")
            else:
                last.update(char=tail, word="", space="")

    def read_template(start: int) -> int:
        """Read template text from ``start`` (after ` or }) to ` or ${."""
        j = start
        while j < n:
            ch = source[j]
            if ch == "\\":
                j += 2
                continue
            if ch == "`":
                strings.append((start, source[start:j]))
                emit(source[start:j], keep_in_code=False, keep_in_mixed=True)
                emit("`", keep_in_code=True, keep_in_mixed=True, operand=True)
                return j + 1
            if ch == "$" and j + 1 < n and source[j + 1] == "{":
                strings.append((start, source[start:j]))
                emit(source[start:j], keep_in_code=False, keep_in_mixed=True)
                emit("${", keep_in_code=True, keep_in_mixed=True)
                template_stack.append(brace_depth)
                return j + 2
            j += 1
        strings.append((start, source[start:n]))
        emit(source[start:n], keep_in_code=False, keep_in_mixed=True)
        return n

    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            end = source.find("\n", i)
            end = n if end < 0 else end
            emit(source[i:end], keep_in_code=False, keep_in_mixed=False)
            i = end
        elif ch == "/" and nxt == "*":
            end = source.find("*/", i + 2)
            end = n if end < 0 else end + 2
            emit(source[i:end], keep_in_code=False, keep_in_mixed=False)
            i = end
        elif ch in "'\"":
            j = i + 1
            while j < n and source[j] != ch and source[j] != "\n":
                j += 2 if source[j] == "\\" else 1
            j = min(j, n)
            strings.append((i + 1, source[i + 1 : j]))
            emit(ch, keep_in_code=True, keep_in_mixed=True)
            emit(source[i + 1 : j], keep_in_code=False, keep_in_mixed=True)
            if j < n and source[j] == ch:
                emit(ch, keep_in_code=True, keep_in_mixed=True, operand=True)
                j += 1
            i = j
        elif ch == "`":
            emit("`", keep_in_code=True, keep_in_mixed=True)
            i = read_template(i + 1)
        elif ch == "{":
            brace_depth += 1
            emit(ch, keep_in_code=True, keep_in_mixed=True)
            i += 1
        elif ch == "}":
            if template_stack and template_stack[-1] == brace_depth:
                template_stack.pop()
                emit("}", keep_in_code=True, keep_in_mixed=True)
                i = read_template(i + 1)
            else:
                brace_depth = max(0, brace_depth - 1)
                emit(ch, keep_in_code=True, keep_in_mixed=True)
                i += 1
        elif ch == "/" and _regex_allowed(last["char"], last["word"]):
            j = i + 1
            in_class = False
            while j < n and source[j] != "\n":
                c = source[j]
                if c == "\\":
                    j += 2
                    continue
                if c == "[":
                    in_class = True
                elif c == "]":
                    in_class = False
                elif c == "/" and not in_class:
                    j += 1
                    break
                j += 1
            while j < n and (source[j].isalpha()):
                j += 1
            j = min(j, n)
            emit(source[i:j], keep_in_code=False, keep_in_mixed=False, operand=True)
            i = j
        else:
            emit(ch, keep_in_code=True, keep_in_mixed=True)
            i += 1
    return JsSource("".join(code), "".join(mixed), tuple(strings))
