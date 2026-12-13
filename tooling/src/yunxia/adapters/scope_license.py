"""Tested scope-license-v1 renderer. Runtime code, never catalog-provided code."""
from html import escape


def literal_text(text):
    # Preserve names and notices as visible text, including inside Markdown table cells.
    entities = {ord(char): f'&#{ord(char)};' for char in '\\|`*_~[]'}
    normalized = text.replace('\r\n', '\n').replace('\r', '\n')
    return escape(normalized, quote=False).translate(entities).replace('\n', '<br>')


def literal_name(name):
    text = literal_text(name)
    # Preformatted names retain significant spaces when displayed or copied.
    if '  ' in name or '\t' in name or name.startswith(' ') or name.endswith(' '):
        return '<pre>' + text.replace('\t', '&#9;') + '</pre>'
    return text


def primary_license_name(files):
    return 'LICENSE.md' if 'LICENSE.md' in files else 'LICENSE.txt'


def render(engine, root, state, mode):
    selected, blockers, adoption_valid = engine.selected, engine.blockers, engine.adoption_valid
    WorkflowError, is_license, md, active_answer = engine.WorkflowError, engine.is_license, engine.md, engine.active_answer
    DRAFT_BASE, OUTPUT_BASE = engine.DRAFT_BASE, engine.OUTPUT_BASE
    agreement = selected(state, mode)
    body = agreement['_text']
    pending = blockers(state)
    if mode == 'adopt':
        if pending:
            raise WorkflowError('ADOPTION_BLOCKED', sorted({p for item in pending for p in item['paths']}))
        if not adoption_valid(state):
            raise WorkflowError('ADOPTION_NOT_CONFIRMED')
    prefix = DRAFT_BASE if mode == 'draft' else OUTPUT_BASE
    previous = state['generations'].get(mode, {}).get('files', {})
    # Preserve an existing project's primary LICENSE and use a separate fixed text.
    license_name = primary_license_name(agreement['files'])
    directory = engine.local(root, OUTPUT_BASE.rstrip('/')) if OUTPUT_BASE else root
    other_licenses = directory.is_dir() and any(
        is_license(path) and (path.is_symlink() or path.is_file())
        and path.relative_to(root).as_posix() not in state['managed_outputs']
        for path in directory.iterdir()
    )
    if other_licenses or prefix + agreement['output_name'] in previous:
        license_name = agreement['output_name']
    identity = state['profile'].get('identity', {})
    delivery = state['profile'].get('delivery', {})
    lines = ['# 项目权利与许可范围', '',
             '状态：' + ('草稿；尚未形成采用声明。' if mode == 'draft' else '依据记录中的用户授权生成；权限依据未经独立核验。'), '',
             '- 项目：' + literal_text(identity.get('project_name', '待确认')),
             '- 许可人：' + literal_name(identity.get('licensor', '待确认'))]
    if 'public_attribution' in identity:
        lines.append('- 公开署名：' + literal_name(identity['public_attribution']))
    lines += ['- 身份：' + literal_text(identity.get('role', '待确认')), '',
              f'- 许可证：{literal_text(agreement["display_name"])}（`{agreement["version"]}`，{md(agreement["status"])}）',
              f'- 协议 ID：`{agreement["agreement_id"]}`',
              f'- 固定全文：`{license_name}`（SHA-256 `{agreement["sha256"]}`）',
              '- 交付范围：' + md(delivery.get('description', '待确认')),
              '- 接收者：' + md(delivery.get('audience', '待确认')), '']
    base_text = None
    if mode == 'adopt':
        choice = state['adoption'].get('version_choice')
        lines += ['采用日期：' + md(state['adoption']['date']), '']
        if choice:
            from ..project import version_choice
            catalog = engine.catalog()
            lines += version_choice.lines(choice, state['selected_agreement'], catalog)
            if choice['base'] != state['selected_agreement']:
                base_text = catalog.resolve(choice['base'])['_text']
                lines += ['基准版全文见 [BASE-LICENSE.md](BASE-LICENSE.md)。实际选版不更换原基准。', '']
        if choice and choice['policy'] == 'follow':
            grant = '下表“所选协议范围”中的内容依原声明及上述版本策略使用。'
        else:
            grant = '上述许可人依据其确认的权限，将下表“所选协议范围”中的内容按上述固定版本授权。'
        lines += [grant + '各行的公开说明可进一步限定该文件中选入的部分。',
                  '分别许可和排除项不因本声明改授；原有有效授权、署名和适用条件按其依据保留。', '']
    lines += ['| 文件 | 内容 SHA-256 | 范围 |', '|---|---|---|']
    names = {'selected': '所选协议范围', 'preserve': '保留原许可', 'exclude': '排除于本次授权', 'pending': '待核'}
    third = ['# 第三方与保留声明', '', '以下范围保留原许可及声明；本清单不认证许可兼容或义务已经履行。', '']
    for rel, item in sorted(state['snapshot']['files'].items()):
        a = active_answer(state, rel)
        disposition = a.get('disposition', 'pending')
        scope = names[disposition]
        if disposition == 'selected' and a.get('public_notice'):
            scope += '<br>公开说明：' + literal_text(a['public_notice'])
        lines.append(f'| {md(rel)} | {item["sha256"]} | {scope} |')
        if disposition == 'preserve':
            third += ['- 对象：' + md(rel), '  声明文件：' + '、'.join(md(p) for p in a['notice_hashes'])]
            if a.get('public_notice'):
                third += ['  公开说明：' + literal_text(a['public_notice'])]
    lines += ['', '范围按列出的内容快照确定。文件名和管理记录不是额外的下游许可条件。',
              '排除项只表示未由本声明授权，不证明其不在交付物中或无需履行其他条件。',
              '扫描覆盖限制与内部证据单独保存；文件整理不能补足缺失的权限。', '']
    if agreement['renderer'] == 'brand-mark-v1':
        from . import brand_mark
        lines += brand_mark.lines(state, mode, active_answer)
    if pending:
        lines += ['待核类别：' + '、'.join(p['code'] for p in pending), '']
    outputs = {prefix + license_name: body, prefix + 'PROJECT-RIGHTS.md': '\n'.join(lines).encode()}
    if base_text is not None:
        outputs[prefix + 'BASE-LICENSE.md'] = base_text
    if any(active_answer(state, p).get('disposition') == 'preserve' for p in state['snapshot']['files']):
        outputs[prefix + 'THIRD-PARTY.md'] = ('\n'.join(third) + '\n').encode()
    elif prefix + 'THIRD-PARTY.md' in previous:
        outputs[prefix + 'THIRD-PARTY.md'] = ('\n'.join(third) + '\n当前记录没有列入保留原许可范围；不等于已证明不存在第三方材料。\n').encode()
    ai = state['profile'].get('public_ai_statement')
    if ai:
        outputs[prefix + 'AI-USAGE.md'] = ('# AI 使用说明\n\n' + md(ai) + '\n').encode()
    elif prefix + 'AI-USAGE.md' in previous:
        outputs[prefix + 'AI-USAGE.md'] = '# AI 使用说明\n\n当前未确认可公开的AI使用摘要；不推定未使用AI。\n'.encode()
    return outputs

