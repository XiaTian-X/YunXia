"""Public, file-specific details for the brand-mark-v1 adoption adapter."""
import re
import unicodedata

from ..common import valid_relative_path
from .scope_license import literal_name, literal_text


REQUIRED = {
    'variant': '图样或变体',
    'material_version': '素材版本',
    'subject': '所指对象',
    'source': '图样来源与声明位置',
    'scope': '权利、用途及限制',
}
OPTIONAL = {
    'visual_standard': '引用的视觉规范及固定位置',
    'avatar_accounts': '获准使用头像的账号及条件',
    'shared_avatar': '第三方共用头像的范围及条件',
    'official_use': '项目身份、官方发行主体及适用范围',
    'attribution': '图样指定署名',
    'exceptions': '例外与其他权利声明',
}
FIELDS = REQUIRED | OPTIONAL


def _public_text(value):
    # Whitespace and formatting characters alone cannot identify a mark or its subject.
    if not isinstance(value, str):
        return False
    visible = False
    for char in value:
        category = unicodedata.category(char)
        if category in ('Cc', 'Cs') and char not in '\t\r\n':
            return False
        if category != 'Cf' and not char.isspace():
            visible = True
    return visible


def validate(value):
    """Reject unknown keys rather than publishing arbitrary private answer data."""
    if not isinstance(value, dict) or not value:
        raise ValueError('BRAND_MARK_INVALID')
    required = set(REQUIRED) | {'sha256'}
    allowed = required | set(OPTIONAL)
    for path, row in value.items():
        if (not valid_relative_path(path) or not _public_text(path) or not isinstance(row, dict)
                or not required <= row.keys() <= allowed
                or not all(_public_text(v) for v in row.values())
                or not re.fullmatch(r'[0-9a-f]{64}', row['sha256'])):
            raise ValueError('BRAND_MARK_INVALID')


def blockers(state, active_answer):
    """A mark decision names one path and the exact bytes confirmed for that path."""
    files = state['snapshot']['files']
    selected = {p for p in files if active_answer(state, p).get('disposition') == 'selected'}
    marks = state['profile'].get('brand_mark', {})
    if 'brand_mark' in state['profile']:
        try:
            validate(marks)
        except ValueError:
            return [{'code': 'BRAND_MARK_INVALID', 'paths': []}]
    stale = {p for p in marks.keys() & files.keys() if marks[p]['sha256'] != files[p]['sha256']}
    issues = (
        ('BRAND_MARK_MISSING', selected - marks.keys()),
        ('BRAND_MARK_STALE', stale),
        ('BRAND_MARK_UNSELECTED', marks.keys() - selected - stale),
    )
    return [{'code': code, 'paths': sorted(paths)} for code, paths in issues if paths]


def lines(state, mode, active_answer):
    """Supplement the shared scope table only with complete, current public records."""
    marks = state['profile'].get('brand_mark')
    if not marks or blockers(state, active_answer):
        return ['标识图样及用途尚待核对，未列出具体安排。', '']

    heading = '拟采用的标识及用途' if mode == 'draft' else '指定标识及用途'
    result = [
        '## ' + heading, '',
        '下列各项与文件范围表中的同一路径和摘要对应。图样所指的对象、素材版本和许可用途分别列明。',
        '仅凭展示或收录图样，不能推定获准将其用作自己的头像、项目标识或官方发行标识。', '',
    ]
    for path, row in sorted(marks.items()):
        result.append('- **图样文件**　' + literal_text(path))
        for key, label in FIELDS.items():
            if key in row:
                escape = literal_name if key == 'attribution' else literal_text
                result.append('  - ' + label + '　' + escape(row[key]))
        result.append('')
    return result


def readme_lines(state, mode, language='zh'):
    """Leave the detailed grant in the declaration linked by the common summary."""
    if mode == 'draft':
        return (['标识用途尚属计划，请按现行授权使用图样。'] if language == 'zh' else
                ['The proposed mark uses are pending. Existing permissions still apply.'])
    return (['图样、素材版本、所指对象与身份用途见标识授权范围。软件许可另依其声明。']
            if language == 'zh' else
            ['See the scope statement for the marks, asset versions, subjects and identity uses. '
             'Consult the separate terms for software.'])
