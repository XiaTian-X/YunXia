"""The single-document mapping syntax emitted by pnpm and Yarn. No YAML tags or aliases."""
import json
import re
from json.decoder import scanstring


class LockYAMLError(ValueError):
    """Unsupported or ambiguous lockfile syntax. Never echo manifest contents."""


class _Value:
    """Read one line; keep scalar spelling (including versions) independent of YAML types."""

    def __init__(self, text):
        self.text = text
        self.pos = 0

    def peek(self):
        return self.text[self.pos:self.pos + 1]

    def spaces(self):
        while self.peek() in (' ', '\t'):
            self.pos += 1

    def consume(self, token):
        if self.peek() != token:
            raise LockYAMLError()
        self.pos += 1

    def quoted(self):
        if self.peek() == '"':
            try:
                value, self.pos = scanstring(self.text, self.pos + 1)
            except ValueError:
                raise LockYAMLError() from None
            if any(0xD800 <= ord(c) <= 0xDFFF for c in value):
                raise LockYAMLError()
            return value
        self.consume("'")
        pieces = []
        while True:
            end = self.text.find("'", self.pos)
            if end < 0:
                raise LockYAMLError()
            pieces.append(self.text[self.pos:end])
            self.pos = end + 1
            if self.peek() != "'":
                return ''.join(pieces)
            self.pos += 1
            pieces.append("'")

    def scalar(self, *, key=False, flow=False):
        if self.peek() in ("'", '"'):
            return self.quoted()
        start = self.pos
        while self.pos < len(self.text):
            ch = self.text[self.pos]
            following = self.text[self.pos + 1:self.pos + 2]
            if ch == '#' and (self.pos == start or self.text[self.pos - 1].isspace()):
                break
            if flow and ch in ',[]{}':
                break
            if ch == ':' and (not following or following in (' ', '\t') or (flow and following in ',[]{}')):
                if not key:
                    raise LockYAMLError()
                break
            self.pos += 1
        value = self.text[start:self.pos].rstrip()
        self.pos = start + len(value)
        if (not value or value[0] in "!&*|>{}[]%@`," or value in ('?', ':', '-')
                or value.startswith(('? ', ': ', '- ')) or (key and value == '<<')):
            raise LockYAMLError()
        return value

    def value(self, depth=0):
        if depth > 64:
            raise LockYAMLError()
        opening = self.peek()
        if opening not in ('{', '['):
            return self.scalar(flow=depth > 0)
        self.pos += 1
        mapping = opening == '{'
        closing = '}' if mapping else ']'
        result = {} if mapping else []
        self.spaces()
        while self.peek() != closing:
            if mapping:
                key = self.scalar(key=True, flow=True)
                self.spaces()
                self.consume(':')
                self.spaces()
                if key in result:
                    raise LockYAMLError()
                result[key] = self.value(depth + 1)
            else:
                result.append(self.value(depth + 1))
            self.spaces()
            if self.peek() == closing:
                break
            self.consume(',')
            self.spaces()
        self.consume(closing)
        return result

    def finish(self):
        end = self.pos
        self.spaces()
        if self.peek() and not (self.peek() == '#' and self.pos > end):
            raise LockYAMLError()


def _block_string(lines, start, parent, style, chomp):
    """Read a block scalar with automatically detected indentation (as emitted by pnpm)."""
    end = start
    indent = None
    while end < len(lines):
        line = lines[end]
        if line.strip(' '):
            n = len(line) - len(line.lstrip(' '))
            if n <= parent:
                break
            if indent is None:
                indent = n
                if any(len(blank) > n for blank in lines[start:end]):
                    raise LockYAMLError()
            elif n < indent:
                raise LockYAMLError()
        end += 1
    pieces = []
    last = None
    for i in range(start, end):
        part = lines[i][indent:] if indent is not None else ''
        if not part:
            continue
        if last is None:
            pieces.append('\n' * (i - start))
        else:
            breaks = i - last
            if style == '>' and not (pieces[-1][:1].isspace() or part[:1].isspace()):
                pieces.append(' ' if breaks == 1 else '\n' * (breaks - 1))
            else:
                pieces.append('\n' * breaks)
        pieces.append(part)
        last = i
    # split('\n') retains a final empty sentinel when the file ends with a line break.
    breaks = min(end, len(lines) - 1) - (start if last is None else last)
    if chomp == '+':
        pieces.append('\n' * breaks)
    elif chomp != '-' and last is not None and breaks > 0:
        pieces.append('\n')
    return ''.join(pieces), end


_BLOCK_HEADER = re.compile(r'([|>])([+-]?)(?:[ \t]+(?:#.*)?)?$')


def _lines(text):
    lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    i = 0
    while i < len(lines):
        raw = lines[i]
        i += 1
        body = raw.lstrip(' ')
        if not body or body.startswith('#'):
            continue
        if any(ord(ch) < 32 and ch != '\t' for ch in body) or body.startswith('\t'):
            raise LockYAMLError()
        indent = len(raw) - len(body)
        # Giving sequence entries their actual indentation also handles a sequence of mappings.
        while body == '-' or body.startswith('- '):
            yield indent, '-'
            tail = body[1:].lstrip(' ')
            if not tail or tail.startswith('#'):
                body = ''
                break
            indent += len(body) - len(tail)
            body = tail
        if not body:
            continue
        header = _BLOCK_HEADER.search(body)
        if header and header.start() and body[header.start() - 1].isspace():
            # A comment or quoted key may also contain a header-looking string.
            reader = _Value(body)
            reader.scalar(key=True)
            reader.spaces()
            if reader.peek() == ':':
                reader.consume(':')
                reader.spaces()
                if reader.pos == header.start():
                    literal, i = _block_string(lines, i, indent, *header.groups())
                    body = body[:reader.pos] + json.dumps(literal)
        yield indent, body


def load_mapping(content):
    """Read generated block/flow collections. Reject other YAML rather than inventing evidence."""
    rows = iter(_lines(content))
    current = next(rows, None)

    def advance():
        nonlocal current
        current = next(rows, None)

    def block(indent, depth):
        if depth > 64:
            raise LockYAMLError()
        sequence = current[1] == '-'
        result = [] if sequence else {}
        while current is not None and current[0] == indent:
            body = current[1]
            if (body == '-') != sequence:
                break
            advance()
            if sequence:
                if current is None or current[0] <= indent:
                    result.append(None)
                else:
                    result.append(block(current[0], depth + 1))
                continue
            if body == '...' and indent == 0 and current is None:
                break
            reader = _Value(body)
            if body.startswith(('{', '[')):
                value = reader.value()
                reader.finish()
                if result:
                    raise LockYAMLError()
                return value
            key = reader.scalar(key=True)
            reader.spaces()
            if reader.peek() != ':':
                # Standalone scalar (e.g. a sequence item), never a continuation of a mapping.
                if result:
                    raise LockYAMLError()
                reader = _Value(body)
                value = reader.value()
                reader.finish()
                return value
            reader.consume(':')
            if reader.peek() not in ('', ' ', '\t') or key in result:
                raise LockYAMLError()
            reader.spaces()
            if reader.peek() and reader.peek() != '#':
                result[key] = reader.value()
                reader.finish()
            elif current is not None and (current[0] > indent or current == (indent, '-')):
                result[key] = block(current[0], depth + 1)
            else:
                result[key] = None
        return result

    if current == (0, '---'):
        advance()
    if current is None or current[0] != 0:
        raise LockYAMLError()
    result = block(0, 0)
    if current is not None or not isinstance(result, dict):
        raise LockYAMLError()
    return result
