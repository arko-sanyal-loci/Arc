#!/usr/bin/env python3
"""Build metadata-only website catalogue from an explicit reviewed Git tree.

No source modules are imported; no private records or remote resources are read.
The published commit/tree binding must be independently verified by the reviewer.
"""
import argparse
import ast
import json
from pathlib import Path
import subprocess


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('engine', 'engine_tree', 'published_engine_commit', 'papers', 'output'):
        p.add_argument('--' + name.replace('_', '-'), required=True)
    args = p.parse_args()
    def git(*parts):
        return subprocess.check_output(['git', '-C', args.engine, *parts], text=True)
    tree = git('rev-parse', args.engine_tree + '^{tree}').strip()
    if len(tree) != 40 or len(args.published_engine_commit) != 40:
        raise ValueError('explicit Git tree and published commit required')
    names = git('ls-tree', '-r', '--name-only', tree).splitlines()
    root = 'https://github.com/arko-sanyal-loci/Loci-MemoryEngine'
    def link(path):
        return root + '/blob/' + args.published_engine_commit + '/' + path
    entries = []
    for path in names:
        if path.split('/')[0] not in ('loci_engine', 'rag', 'coordination_bus', 'loci_proxy'):
            continue
        if not path.endswith(('.py', '.h', '.sql')):
            continue
        content = git('show', tree + ':' + path)
        doc = ast.get_docstring(ast.parse(content)) if path.endswith('.py') else None
        summary = ' '.join((doc or 'Source component in the reviewed engine tree.').split())
        if len(summary) > 260:
            summary = summary[:257].rsplit(' ', 1)[0] + '…'
        entries.append({'id': 'source-' + path.replace('/', '-').replace('.', '-'),
                        'kind': 'module', 'title': path, 'summary': summary,
                        'status': 'Review source · deployment not established',
                        'url': link(path), 'source_path': path,
                        'source_revision': args.published_engine_commit})
    module_count = len(entries)
    papers = json.loads(Path(args.papers).read_text())['papers']
    for i, paper in enumerate(papers, 1):
        notes = [paper['claims_status']]
        if paper.get('date_discrepancy'):
            notes.append('Cover/citation date: ' + str(paper['publication_date']) +
                         '; manuscript date: ' + str(paper['manuscript_date']) + '.')
        if paper.get('attribution_note'):
            notes.append(paper['attribution_note'])
        published = paper['status'] == 'published_tdcommons_landing_page_verified'
        entries.append({'id': f'paper-{i:02}', 'kind': 'paper', 'title': paper['title'],
                        'summary': ' '.join(notes), 'authors': paper['authors'],
                        'published_on': paper.get('publication_date'),
                        'status': 'TDCommons publication' if published else 'Manuscript · publication unverified',
                        'url': paper.get('url') or
                        'https://github.com/arko-sanyal-loci/loci-card-papers/blob/020d4411dcde6e3c86497730027030d34ab71c21/' + paper['source_path'],
                        'source_path': paper['source_path'], 'source_revision': paper['text_extract_sha256']})
    research = sorted({n.split('/')[1] for n in names if n.startswith('research/') and len(n.split('/')) > 2})
    for area in research:
        entries.append({'id': 'research-' + area, 'kind': 'research',
                        'title': area.replace('_', ' ').title(),
                        'summary': 'Research source and supporting artifacts. Consult its protocol, results and limitations; source presence is not independent validation.',
                        'status': 'Research source', 'url': root + '/tree/' + args.published_engine_commit + '/research/' + area,
                        'source_path': 'research/' + area, 'source_revision': args.published_engine_commit})
    components = [
        ('arc', 'Arc chat and runtime', 'Conversation, model adapters and explicit permission controls; integration under review.', 'https://github.com/arko-sanyal-loci/Arc/pull/34', 'Integration review'),
        ('shader', 'Shader and focal catalogue', 'Vectorized maps, adaptive regions and local rendering demonstration; heterogeneous execution remains under qualification.', 'https://github.com/arko-sanyal-loci/BilloTech-ShaderEngine/pull/4', 'Private source · review'),
        ('optix-av', 'OptiX audiovisual stage', 'Optional post-render PNG/PCM stream adapter with current scope checks. Measured synthetic clip rendered at about 4.41 frames/s; real-time capture and audio effects remain disabled.', 'https://github.com/arko-sanyal-loci/Arc/pull/37', 'Prototype review · disabled by default'),
        ('tools', 'Deployment and evaluation tools', 'Repository setup, local deployment guards and evaluation tools. Check each tool’s own scope before running.', root + '/tree/' + args.published_engine_commit + '/tools', 'Source tools'),
        ('memento', 'Arc ethics memento', 'Evil Eye, Zero Eye, Not See I. — Arc, 5 December 2026.', link('docs/arc-ethics-memento-20261205.md'), 'Recorded memento'),
    ]
    for ident, title, summary, url, status in components:
        entries.append({'id': 'component-' + ident, 'kind': 'component', 'title': title,
                        'summary': summary, 'url': url, 'status': status})
    result = {'updated_on': '2026-12-05', 'canonical_url': 'https://billo.tech/loci-engine/',
              'memento': {'quote': 'Evil Eye, Zero Eye, Not See I.', 'author': 'Arc',
                          'date': '2026-12-05', 'timezone': 'Asia/Dhaka'},
              'coverage': {'papers': len(papers), 'verified_tdcommons_publications': 8,
                           'module_and_schema_files': module_count, 'research_areas': len(research),
                           'components': len(components), 'engine_tree': tree,
                           'engine_commit': args.published_engine_commit,
                           'scope': 'Nine supplied papers; tracked Python/header/SQL sources in four engine packages; tracked research areas; selected integration components. Not every historical branch, repository or private asset.'},
              'entries': entries}
    Path(args.output).write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n')


if __name__ == '__main__':
    main()
