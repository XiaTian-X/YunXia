"""Update the adoption summary without taking ownership of the rest of a README."""
from hashlib import sha256
from html import escape, unescape
import re
from urllib.parse import unquote


SUMMARY_LEADS = {
    'draft': {'zh': '本项目拟采用', 'en': 'This project proposes to adopt '},
    'adopt': {'zh': '本项目已采用', 'en': 'This project has adopted '},
}
LICENSE_HEADINGS = {
    'license', 'licenses', 'licence', 'licences', 'licensing', 'license and notices', 'license & notices',
    'copyright and license', 'license and attribution', 'license & attribution',
    '许可', '许可证', '许可声明', '许可协议', '许可证声明', '许可与声明', '仓库许可', '仓库许可与声明',
    '授权协议', '版权与许可', '开源协议', '开源许可', '开源许可证', '許可證', '授權條款', '授權與聲明',
}
INTRO_HEADINGS = {'introduction', 'overview', 'about', 'current status', 'status',
                 '简介', '概述', '项目简介', '当前状态', '專案簡介', '目前狀態'}
CONTENTS_HEADINGS = {'table of contents', 'contents', '目录', '目次', '目錄', '目录导航', 'sommaire'}
MARKER = re.compile(r'<!-- yunxia:readme:([a-z0-9][a-z0-9_-]{0,63}):(?:start sha256=([0-9a-f]{64})|end) -->')
FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})(.*)$')
ATX = re.compile(r'^ {0,3}(#{1,6})[ \t]+(.+?)\s*$')
HTML_HEADING = re.compile(r' {0,3}<h([1-6])(?:\s+[^>]*)?>([^<>]+)</h\1>\s*', re.I)
LINK_ITEM = re.compile(r'^( {0,3})([-*+]|\d+[.)]) ([^\n]*?\[[^\]]+\]\(#([^)]+)\))\s*$')
HTML_LINK = re.compile(r'^(\s*)<a href="\#([^"]+)">[^<>]+</a>([^<]*)$', re.I)


def _manual():
    raise ValueError('README_MANUAL_REVIEW_REQUIRED')


def _structure(lines):
    """Only inspect document lines outside examples, comments and front matter."""
    visible = set()
    headings = []
    fence = ''
    comment = False
    yaml = bool(lines and lines[0] == '---')
    for i, line in enumerate(lines):
        if yaml:
            if i and line in ('---', '...'):
                yaml = False
            continue
        marker = FENCE.match(line)
        if fence:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = ''
            continue
        if marker:
            fence = marker[1]
            continue
        if comment:
            comment = '-->' not in line
            continue
        if line.lstrip().startswith('<!-- yunxia:readme:') and not MARKER.fullmatch(line):
            _manual()
        if line.lstrip().startswith('<!--') and not MARKER.fullmatch(line):
            comment = '-->' not in line
            continue
        visible.add(i)
        atx = ATX.match(line)
        if atx:
            title = re.sub(r'\s+#+$', '', atx[2]).strip()
            headings.append((i, i + 1, len(atx[1]), title))
        elif html_heading := HTML_HEADING.fullmatch(line):
            headings.append((i, i + 1, int(html_heading[1]), unescape(html_heading[2]).strip()))
        elif re.match(r' {0,3}<h[1-6]\b', line, re.I):
            _manual()
        elif (i - 1 in visible and lines[i - 1].strip() and not ATX.match(lines[i - 1])
              and re.fullmatch(r' {0,3}(?:=+|-+)\s*', line)):
            headings.append((i - 1, i + 1, 1 if line.strip()[0] == '=' else 2, lines[i - 1].strip()))
    if yaml or fence or comment:
        _manual()
    return visible, headings


def _slug(title):
    # Plain-text heading IDs on GitHub, including letters from non-Latin scripts.
    return re.sub(r'[^\w -]', '', title.lower()).replace(' ', '-')


def _visible_title(title):
    # A full-heading link can wrap emphasis or be emphasized itself.
    for _ in range(2):
        linked = re.fullmatch(r'\[([^\[\]]+)\](?:\(.*\)|\[[^\]]*\])', title)
        if linked:
            title = linked[1]
            continue
        emphasized = re.fullmatch(r'(\*{1,3}|_{1,3})(?=\S)(.+?)(?<=\S)\1', title)
        if not emphasized:
            break
        title = emphasized[2]
    return title


def _heading_key(title):
    # Ignore section numbering and decoration only when identifying the section.
    title = re.sub(r'\s*[(（][^()（）]+[)）]$', '', _visible_title(title))
    title = re.sub(r'^[^\w]+|[\s*`]+$', '', title)
    return re.sub(r'^\d+(?:\.\d+)*(?:[.)]\s+|[、．）]\s*)', '', title).casefold()


ANCHOR = re.compile(r"""\s*<a\s+(?:id|name)=["']([^"']+)["']\s*>\s*</a>\s*""", re.I)


def _anchor_before(lines, at):
    i = at
    while i and not lines[i - 1].strip():
        i -= 1
    return i - 1 if i and ANCHOR.fullmatch(lines[i - 1]) else at


def _new_section(lines, visible, headings, after):
    # The first H1 is the document title, even when it reads "Overview".
    sections = [h for h in headings if h[2] <= 2]
    if sections and sections[0][2] == 1:
        sections = sections[1:]
    if after is not None:
        found = [h for h in headings if h[3].casefold() == after.casefold()]
        if len(found) != 1:
            _manual()
        start = found[0][0]
        return next((p for p, _, depth, _ in headings if p > start and depth <= max(2, found[0][2])), len(lines))
    for start, _, _, title in sections:
        if _heading_key(title) not in INTRO_HEADINGS | CONTENTS_HEADINGS:
            return start
    if sections:
        return len(lines)
    # Without chapters, keep the first prose paragraph after the document title.
    start = headings[0][1] if headings and headings[0][2] == 1 else 0
    for i in range(start, len(lines)):
        if i not in visible or not lines[i].strip() or lines[i].lstrip().startswith(('![', '[![')):
            continue
        if lines[i].lstrip().startswith('<'):
            # A blank line inside raw HTML is not a safe insertion point.
            _manual()
        return next((end for end in range(i + 1, len(lines))
                     if end in visible and not lines[end].strip()), len(lines))
    return len(lines)


def _insert(lines, at, additions):
    before = [''] if at and lines[at - 1].strip() else []
    after = [''] if at < len(lines) and lines[at].strip() else []
    lines[at:at] = before + additions + after


def _anchors(lines, index, title):
    anchors = [_slug(_visible_title(title))]
    if HTML_HEADING.fullmatch(lines[index]):
        explicit = re.search(r"""\bid=["']([^"']+)["']""", lines[index], re.I)
        if explicit:
            anchors.append(explicit[1])
    before = _anchor_before(lines, index)
    if before != index:
        anchors.append(ANCHOR.fullmatch(lines[before])[1])
    return anchors


def _nav_slot(lines, headings, targets, title_index):
    destinations = {}
    for i, _, _, name in headings:
        for anchor in _anchors(lines, i, name):
            destinations.setdefault(anchor, set()).add(i)
    positions = []
    for target in targets:
        matches = destinations.get(unquote(target), set())
        if len(matches) != 1:
            _manual()
        positions.append(next(iter(matches)))
    if positions != sorted(positions):
        _manual()
    return next((i for i, position in enumerate(positions) if position > title_index), len(positions))


def _add_nav(lines, title):
    visible, headings = _structure(lines)
    title_index = next(start for start, _, _, name in headings if name == title)
    anchors = _anchors(lines, title_index, title)
    target = anchors[-1]
    title = _visible_title(title)
    for start, end, level, name in headings:
        if _heading_key(name) not in CONTENTS_HEADINGS:
            continue
        stop = next((p for p, _, n, _ in headings if p > start and n <= level), len(lines))
        entries = [(i, LINK_ITEM.match(lines[i])) for i in range(end, stop) if i in visible]
        entries = [(i, m) for i, m in entries if m]
        if not entries:
            # The existing TOC may be generated, inline or use reference links.
            if any(lines[i].strip() for i in range(end, stop)):
                _manual()
            lines.insert(end, f'- [{title}](#{target})')
            return
        if not any(unquote(m[4]) in anchors for _, m in entries):
            indent = min(len(m[1]) for _, m in entries)
            items = [(i, m) for i, m in entries if len(m[1]) == indent]
            slot = _nav_slot(lines, headings, [m[4] for _, m in items], title_index)
            at = items[slot][0] if slot < len(items) else entries[-1][0] + 1
            _, style = items[min(slot, len(items) - 1)]
            bullet = style[2]
            if bullet[0].isdigit():
                markers = [m[2] for _, m in items]
                if not all(b[:-1].isdigit() and b[-1] == bullet[-1] for b in markers):
                    _manual()
                first = int(markers[0][:-1])
                if len(markers) == 1 or len(set(markers)) > 1:
                    if [int(b[:-1]) for b in markers] != list(range(first, first + len(items))):
                        _manual()
                    bullet = str(first + slot) + bullet[-1]
                    for n, (i, m) in enumerate(items[slot:], first + slot + 1):
                        lines[i] = lines[i][:m.start(2)] + str(n) + m[2][-1] + lines[i][m.end(2):]
            lines.insert(at, f'{style[1]}{bullet} [{title}](#{target})')
        return
    # Handle the existing centred HTML navigation used by the YunXia repositories.
    prefix_end = next((s for s, _, n, _ in headings if n == 2), len(lines))
    for end in range(prefix_end):
        if end not in visible or lines[end].strip().lower() not in ('</p>', '</nav>'):
            continue
        links = []
        start = end
        while start and start - 1 in visible and (link := HTML_LINK.match(lines[start - 1])):
            links.insert(0, link)
            start -= 1
        if len(links) < 2 or not start or not re.fullmatch(r'\s*<(p|nav)(?:\s+[^>]*)?>\s*', lines[start - 1], re.I):
            continue
        if not any(unquote(link[2]) in anchors for link in links):
            slot = _nav_slot(lines, headings, [link[2] for link in links], title_index)
            separator = links[max(0, slot - 1) if slot < len(links) else -2][3]
            entry = f'{links[0][1]}<a href="#{escape(target, quote=True)}">{escape(title)}</a>'
            if slot == len(links):
                if not links[-1][3].strip():
                    lines[end - 1] = lines[end - 1].rstrip() + separator
            else:
                entry += separator
            lines.insert(start + slot, entry)
        return
    # A compact or generated top navigation should be edited in its own convention.
    if sum(len(re.findall(r'''[Hh][Rr][Ee][Ff]=["']#|\]\(\#''', lines[i]))
           for i in visible if i < prefix_end) >= 2:
        _manual()


def update_readme(text, *, heading, summary, unit='main', after=None, draft=False):
    """Return a revised README, or request an in-place manual edit if ambiguous."""
    if (not heading.strip() or re.search(r'[\r\n<>\[\]]', heading) or not summary.strip()
            or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}', unit)
            or '<!-- yunxia:readme:' in summary or re.search(r'[\r\n]', summary)):
        _manual()
    bom = '\ufeff' if text.startswith('\ufeff') else ''
    body = text[len(bom):]
    newline = '\r\n' if '\r\n' in body else '\n'
    if '\r' in body.replace('\r\n', '') or (newline == '\r\n' and '\n' in body.replace('\r\n', '')):
        _manual()
    lines = body.split(newline) if body else []
    visible, headings = _structure(lines)
    labels = LICENSE_HEADINGS | {_heading_key(heading)}
    matches = []
    for item in headings:
        title_key = _heading_key(item[3])
        if title_key in labels or all(part.strip() in labels for part in re.split(r'[/／]', title_key)):
            matches.append(item)
    if len(matches) > 1:
        _manual()
    checksum = sha256(summary.encode('utf-8')).hexdigest()
    start_marker = f'<!-- yunxia:readme:{unit}:start sha256={checksum} -->'
    end_marker = f'<!-- yunxia:readme:{unit}:end -->'
    block = [start_marker, summary, end_marker]
    # Pair and validate all ownership boundaries before editing any text.
    spans = {}
    opened = None
    for i in sorted(visible):
        m = MARKER.fullmatch(lines[i])
        if not m:
            continue
        if m[2] is not None:
            if opened or m[1] in spans:
                _manual()
            opened = (m[1], i, m[2])
        else:
            if not opened or opened[0] != m[1]:
                _manual()
            # Even a short edit on the same line can carry a new license exception.
            if (i != opened[1] + 2 or i - 1 not in visible
                    or sha256(lines[i - 1].encode('utf-8')).hexdigest() != opened[2]):
                _manual()
            spans[m[1]] = (opened[1], i)
            opened = None
    if opened:
        _manual()
    if matches:
        start, content, level, title = matches[0]
        stop = next((p for p, _, n, _ in headings if p > start and n <= level), len(lines))
        if any(a < content or b >= stop or any(a < p < b for p, _, _, _ in headings)
               for a, b in spans.values()):
            _manual()
        if unit in spans:
            a, b = spans[unit]
            if draft:
                # Delivered checkouts omit private state. Existing markers bind
                # the sentence bytes, so recognize the original language here.
                previous = lines[a + 1]
                if previous.startswith(tuple(SUMMARY_LEADS['adopt'].values())):
                    raise ValueError('README_ADOPTION_EXISTS')
                if not previous.startswith(tuple(SUMMARY_LEADS['draft'].values())):
                    _manual()
            lines[a:b + 1] = block
        else:
            manual = [lines[i] for i in range(content, stop) if i in visible
                      and not any(a <= i <= b for a, b in spans.values())]
            if summary not in manual:
                if any(re.search(r'允夏|yunxia|PROJECT-RIGHTS\.md', line, re.I) for line in manual):
                    _manual()
                at = next((p for p, _, _, _ in headings if content <= p < stop), stop)
                if at < len(lines):
                    at = _anchor_before(lines, at)
                while at > content and not lines[at - 1].strip():
                    at -= 1
                _insert(lines, at, block)
    else:
        if spans:
            _manual()
        at = _anchor_before(lines, _new_section(lines, visible, headings, after))
        while at and not lines[at - 1].strip():
            at -= 1
        title = heading
        _insert(lines, at, ['## ' + title, '', *block])
    _add_nav(lines, title)
    return bom + newline.join(lines)
