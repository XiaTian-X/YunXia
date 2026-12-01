"""Read a named Android main variant exported from AGP's runtime configuration."""
import re
from collections import Counter


def label(value):
    return (isinstance(value, str) and len(value) <= 256 and value not in ('.', '..')
            and re.fullmatch(r'[\w.+-]+', value) is not None)


def project_name(value):
    return (isinstance(value, str) and value == value.strip() and len(value) <= 256
            and value not in ('.', '..') and re.fullmatch(r'[\w.+ -]+', value) is not None)


def project_path(value):
    return isinstance(value, str) and value.startswith(':') and (
        value == ':' or all(project_name(part) for part in value[1:].split(':')))


def scope(doc):
    module, variant, build = doc.get('module'), doc.get('variant'), doc.get('buildType')
    flavors = doc.get('productFlavors')
    if not project_path(module) or not label(variant) or not label(build) or not isinstance(flavors, list):
        return None
    dimensions = set()
    parts = []
    for entry in flavors:
        if not isinstance(entry, dict) or not label(entry.get('dimension')) or not label(entry.get('value')):
            return None
        if entry['dimension'] in dimensions:
            return None
        dimensions.add(entry['dimension'])
        parts.append(entry['value'])
    parts.append(build)
    variant_name = parts[0] + ''.join(part[:1].upper() + part[1:] for part in parts[1:])
    if variant != variant_name or doc.get('configuration') != variant + 'RuntimeClasspath':
        return None
    return {'module': module, 'variant': variant, 'build_type': build,
            'product_flavors': [{'dimension': entry['dimension'], 'value': entry['value']} for entry in flavors],
            'configuration': doc['configuration']}


def reference(value):
    return isinstance(value, str) and re.fullmatch(r'n[0-9]{1,12}', value) is not None


def gradle_report(doc):
    result = {'format': 'gradle-resolution', 'evidence_kind': 'resolved_runtime_graph',
              'components': [], 'relationships': [], 'constraints': [], 'unresolved': [], 'issues': []}
    problems = set()

    def issue(reason, field):
        if (reason, field) not in problems:
            problems.add((reason, field))
            result['issues'].append({'reason': reason, 'field': field})

    if not isinstance(doc, dict) or doc.get('format') != 'yunxia-gradle-resolution':
        issue('unrecognized_gradle_report', 'format')
        return result
    if type(doc.get('formatVersion')) is not int or doc['formatVersion'] != 1:
        issue('unsupported_gradle_report_version', 'formatVersion')
        return result
    selection = scope(doc)
    if selection is None:
        issue('invalid_android_variant_scope', 'configuration')
        return result
    if label(doc.get('gradleVersion')):
        result['gradle_version'] = doc['gradleVersion']
    if label(doc.get('androidPluginVersion')):
        result['android_plugin_version'] = doc['androidPluginVersion']

    def entries(key):
        value = doc.get(key)
        if isinstance(value, list):
            return value
        issue('invalid_gradle_field', key)
        return []

    nodes = entries('components')
    ids = Counter(item['id'] for item in nodes if isinstance(item, dict) and reference(item.get('id')))
    by_id = {}
    for index, item in enumerate(nodes):
        field = f'components[{index}]'
        if not isinstance(item, dict) or not reference(item.get('id')):
            issue('invalid_gradle_component', field)
            continue
        ref = item['id']
        if ids[ref] != 1:
            issue('duplicate_gradle_component_id', field)
            continue
        kind = item.get('kind')
        node = {'id': ref}
        if kind == 'project' and project_name(item.get('name')) and project_path(item.get('project')):
            node.update(kind='project', name=item['name'], project=item['project'])
        elif kind == 'module' and all(label(item.get(k)) for k in ('group', 'name', 'version')):
            node.update(kind='module', group=item['group'], name=item['name'], version=item['version'])
        else:
            issue('unidentified_gradle_component', field)
            node['kind'] = 'unknown'
        for key in ('usage', 'category'):
            if label(item.get(key)):
                node[key] = item[key]
        by_id[ref] = node
        result['components'].append(node)

    root = doc.get('root')
    subject = by_id.get(root) if reference(root) else None
    if not subject or subject.get('project') != selection['module']:
        issue('invalid_gradle_root', 'root')
        return result
    result['android'] = selection
    result['root'] = root
    result['graph_evidence'] = 'reported' if isinstance(doc.get('edges'), list) else 'unknown'
    for index, edge in enumerate(entries('edges')):
        field = f'edges[{index}]'
        if not isinstance(edge, dict) or not reference(edge.get('from')) or edge['from'] not in by_id:
            issue('invalid_gradle_edge', field)
            continue
        kind = edge.get('kind')
        if kind == 'unresolved':
            issue('unresolved_dependency', edge['from'])
            missing = {'from': edge['from']}
            req = edge.get('requested')
            if isinstance(req, dict) and all(label(req.get(key)) for key in ('group', 'name', 'version')):
                missing['requested'] = {key: req[key] for key in ('group', 'name', 'version')}
            result['unresolved'].append(missing)
        elif (kind not in ('constraint', 'depends_on') or not reference(edge.get('to'))
              or edge['to'] not in by_id):
            issue('invalid_gradle_edge', field)
        else:
            result['constraints' if kind == 'constraint' else 'relationships'].append(
                {'from': edge['from'], 'to': edge['to'], 'kind': kind})
    for reason in entries('issues'):
        if reason in ('direct_file_dependencies_not_in_resolution_graph', 'file_dependencies_not_in_resolution_graph',
                      'file_dependency_coverage_unknown', 'unknown_component', 'unresolved_dependency'):
            issue(reason, 'export')
        else:
            issue('unrecognized_gradle_export_issue', 'export')
    return result
