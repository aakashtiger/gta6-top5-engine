"""One read-only snapshot of pools, formats, critics, failures and the queue.

The Studio window and the CLI both need the same answer to "what is actually
ready?". Re-deriving it in two places let the dashboard drift from the pool and
the release ledger. This module is the single view: it reads the files the
pipeline already writes and never mutates production state.
"""
from __future__ import annotations

import json
from pathlib import Path

import failures
import formats
import discovery
import publish_schedule
import source_coverage
import systemview
import top5_engine
from workspace import ROOT

OUT = ROOT / 'studio'


def _read(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}


def _acquisition(pool):
    """Discovered-but-never-fetched methods, computed without mutating the pool."""
    try:
        import content_pool
        return content_pool.acquisition_audit(pool)
    except Exception:
        return []


def pools():
    rows = []
    for path in sorted((ROOT / 'outputs' / 'pool').glob('*/pool.json')):
        data = _read(path)
        counts = {}
        for card in data.get('candidates') or []:
            status = card.get('status') or 'unknown'
            counts[status] = counts.get(status, 0) + 1
        plan = _read(path.parent / 'plan.json')
        rows.append({
            'id': data.get('id') or path.parent.name,
            'path': str(path.parent),
            'candidates': len(data.get('candidates') or []),
            'by_status': counts,
            'qualified': counts.get('qualified', 0),
            'acquisition': _acquisition(data),
            'lanes': [{'format': lane.get('format'), 'status': lane.get('status'),
                       'candidates': len(lane.get('candidates') or []),
                       'reason': lane.get('reason')}
                      for lane in (plan.get('plans') or [])],
            'planned_at': plan.get('planned_at'),
        })
    return rows


def episodes():
    rows = []
    for folder in top5_engine.entries():
        episode = _read(folder / 'episode.json')
        state = _read(folder / 'state.json')
        project = folder / 'project'
        critic = _read(project / 'critic-report.json')
        rows.append({
            'id': episode.get('id') or folder.name,
            'format': episode.get('format') or formats.CONTENT_TYPE_FORMATS.get(episode.get('content_type')),
            'content_type': episode.get('content_type'),
            'theme': episode.get('theme'),
            'status': state.get('status'),
            'detail': state.get('detail'),
            'moments': len(episode.get('moments') or []),
            'duration': (critic.get('duration') if isinstance(critic, dict) else None),
            'critic_passed': critic.get('passed') if isinstance(critic, dict) else None,
            'critic_failures': [row.get('id') for row in (critic.get('failures') or [])],
            'has_export': (project / 'short.mp4').is_file(),
            'export_sha256': state.get('export_sha256'),
            'next_action': state.get('detail'),
        })
    return rows


def clips():
    rows = []
    for batch in sorted((ROOT / 'outputs' / 'clips').glob('*/batch.json')):
        data = _read(batch)
        for clip in data.get('clips') or []:
            folder = batch.parent / 'videos' / str(clip.get('id'))
            state = _read(folder / 'state.json')
            critic = _read(folder / 'project' / 'critic-report.json')
            rows.append({
                'batch': data.get('id') or batch.parent.name,
                'id': clip.get('id'),
                'title': clip.get('title'),
                'status': state.get('status'),
                'critic_passed': critic.get('passed') if isinstance(critic, dict) else None,
                'critic_failures': [row.get('id') for row in (critic.get('failures') or [])],
            })
    return rows


def snapshot(at=None):
    system = systemview.snapshot()
    contract_rows = []
    for row in formats.formats():
        applies = formats.applicability(row)
        contract_rows.append({
            'id': row['id'], 'label': row['label'], 'category': row['category'],
            'status': row['status'], 'engine': row['engine'],
            'content_type': row['content_type'],
            'duration_seconds': row.get('duration_seconds'),
            'gates': list(row.get('gates') or []),
            'required_gates': applies['required_gates'],
            'advisory_checks': applies['advisory_checks'],
            'not_applicable': applies['not_applicable'],
            'narration': bool((row.get('script') or {}).get('narration')),
        })
    schedule = publish_schedule.describe(at)
    schedule['entries'] = publish_schedule.entries()
    settings = _read(ROOT / 'top5' / 'settings.json')
    return {
        'accounts': {
            'youtube': (settings.get('youtube') or {}).get('handle'),
            'instagram': (settings.get('instagram') or {}).get('handle'),
        },
        'release': {
            'schedule_only': settings.get('schedule_only'),
            'gap_minutes': settings.get('release_gap_minutes'),
            'schedule': schedule,
        },
        'formats': contract_rows,
        'categories': system['categories'],
        'gates': system['gates'],
        'games': system['games'],
        'pipeline': system['pipeline'],
        'ledger': system['ledger'],
        'system_summary': system['summary'],
        'pools': pools(),
        'episodes': episodes(),
        'clips': clips(),
        'coverage': source_coverage.summary(),
        'findings': len(discovery.distinct()),
        'failures': failures.summary(),
        'recurring_failures': failures.recurring(threshold=2),
    }


def render_html(value):
    accounts = value.get('accounts') or {}
    release = value.get('release') or {}
    schedule = release.get('schedule') or {}
    lines = [
        '<!doctype html><html><head><meta charset="utf-8">',
        '<title>Content production dashboard</title>',
        '<style>body{font:15px system-ui,sans-serif;margin:24px;color:#111}'
        'h1{font-size:22px}h2{font-size:17px;margin-top:28px}'
        'table{border-collapse:collapse;width:100%;margin-top:8px}'
        'th,td{border-bottom:1px solid #ddd;padding:6px 8px;text-align:left;vertical-align:top}'
        'th{background:#f4f4f4}.ok{color:#0a7a35}.bad{color:#b00020}.muted{color:#666}'
        '</style></head><body>',
        '<h1>Content production dashboard</h1>',
        f'<p class="muted">YouTube {accounts.get("youtube")} / Instagram {accounts.get("instagram")} · '
        f'schedule only: {release.get("schedule_only")} · {release.get("gap_minutes")} minute gap</p>',
        '<h2>Categories</h2><table><tr><th>Category</th><th>State</th>'
        '<th>Formats</th><th>Adapter</th></tr>',
    ]
    for row in value.get('categories') or []:
        active = ', '.join(row.get('active_formats') or []) or 'no active format'
        lines.append(f'<tr><td>{row["label"]}<br><span class="muted">{row["id"]}</span></td>'
                     f'<td>{row["state"]}</td><td>{active}'
                     f'<br><span class="muted">{row.get("format_count", 0)} registered</span></td>'
                     f'<td>{row.get("adapter") or "—"}</td></tr>')
    lines.append('</table><h2>Formats</h2><table><tr><th>Format</th><th>Category</th>'
                 '<th>Status</th><th>Engine</th><th>Duration</th><th>Narration</th>'
                 '<th>Required gates</th></tr>')
    for row in value.get('formats') or []:
        required = ', '.join(row.get('required_gates') or []) or '—'
        advisory = ', '.join(row.get('advisory_checks') or [])
        lines.append(f'<tr><td>{row["label"]}<br><span class="muted">{row["id"]}</span></td>'
                     f'<td>{row["category"]}</td><td>{row["status"]}</td>'
                     f'<td>{row["engine"]}</td><td>{row["duration_seconds"]}</td>'
                     f'<td>{"scripted" if row.get("narration") else "native audio"}</td>'
                     f'<td>{required}'
                     + (f'<br><span class="muted">advisory: {advisory}</span>' if advisory else '')
                     + '</td></tr>')
    lines.append('</table><h2>Hard content gates</h2>')
    for key, gate in (value.get('gates') or {}).items():
        fields = ', '.join(gate.get('fields') or [])
        lines.append(f'<p><strong>{gate.get("title")}</strong> '
                     f'<span class="muted">{gate.get("module")}</span><br>'
                     f'{gate.get("enforces")}<br>'
                     f'<span class="muted">fields: {fields}; applies to: '
                     f'{", ".join(gate.get("applies_to") or []) or "none"}</span></p>')
    ledger = value.get('ledger') or {}
    counts = ledger.get('counts') or {}
    lines.append('<h2>Rule ledger</h2>')
    lines.append(f'<p>Version {ledger.get("version")} (updated {ledger.get("updated")}): '
                 f'<span class="ok">{counts.get("enforced", 0)} enforced</span>, '
                 f'{counts.get("advisory", 0)} advisory, '
                 f'{counts.get("unstated_in_code", 0)} unstated, '
                 f'<span class="bad">{counts.get("conflicting", 0)} conflicting</span>.</p>')
    if ledger.get('rules'):
        lines.append('<table><tr><th>Group</th><th>Rule</th><th>Enforcement</th>'
                     '<th>Status</th></tr>')
        for row in ledger['rules']:
            lines.append(f'<tr><td>{row.get("group")}</td>'
                         f'<td>{row.get("rule")}<br><span class="muted">'
                         f'{row.get("source", "")}</span></td>'
                         f'<td>{row.get("enforcement")}</td>'
                         f'<td>{row.get("status")}</td></tr>')
        lines.append('</table>')
    lines.append('<h2>Game registry</h2>')
    if value.get('games'):
        lines.append('<table><tr><th>Game</th><th>Publisher</th>'
                     '<th>Accepted names</th><th>Not a stand-in for</th></tr>')
        for row in value['games']:
            lines.append(f'<tr><td>{row.get("label")}<br><span class="muted">'
                         f'{row.get("id")}</span></td><td>{row.get("publisher") or "—"}</td>'
                         f'<td>{", ".join(row.get("aliases") or [])}</td>'
                         f'<td>{", ".join(row.get("legacy") or []) or "none"}</td></tr>')
        lines.append('</table>')
    else:
        lines.append('<p class="muted">No game is registered.</p>')
    lines.append('<h2>Pools</h2>')
    if value.get('pools'):
        lines.append('<table><tr><th>Pool</th><th>Candidates</th><th>Qualified</th>'
                     '<th>Lanes</th></tr>')
        for row in value['pools']:
            lanes = '<br>'.join(f'{lane.get("format")}: {lane.get("status")} '
                                f'({lane.get("candidates")} cards)'
                                + (f' — {lane.get("reason")}' if lane.get('reason') else '')
                                for lane in row.get('lanes') or [])
            lines.append(f'<tr><td>{row["id"]}<br><span class="muted">{row["path"]}</span></td>'
                         f'<td>{row["candidates"]}</td><td>{row["qualified"]}</td>'
                         f'<td>{lanes or "<span class=muted>not planned</span>"}</td></tr>')
        lines.append('</table>')
    else:
        lines.append('<p class="muted">No shared pool yet.</p>')
    lines.append('<h2>Episodes</h2>')
    if value.get('episodes'):
        lines.append('<table><tr><th>Episode</th><th>Format</th><th>State</th>'
                     '<th>Moments</th><th>Critic</th><th>Export</th></tr>')
        for row in value['episodes']:
            critic_state = ('<span class="ok">passed</span>' if row['critic_passed'] is True
                            else '<span class="bad">' + ', '.join(row['critic_failures']) + '</span>'
                            if row['critic_failures'] else '<span class="muted">not run</span>')
            lines.append(f'<tr><td>{row["id"]}</td><td>{row["format"]}</td>'
                         f'<td>{row["status"]}<br><span class="muted">{row["detail"] or ""}</span></td>'
                         f'<td>{row["moments"]}</td><td>{critic_state}</td>'
                         f'<td>{"yes" if row["has_export"] else "no"}</td></tr>')
        lines.append('</table>')
    else:
        lines.append('<p class="muted">No episodes on disk.</p>')
    lines.append('<h2>Clips</h2>')
    if value.get('clips'):
        lines.append('<table><tr><th>Batch / clip</th><th>State</th><th>Critic</th></tr>')
        for row in value['clips']:
            critic_state = 'passed' if row['critic_passed'] is True else ', '.join(row['critic_failures']) or 'not run'
            lines.append(f'<tr><td>{row["batch"]} / {row["id"]}<br>'
                         f'<span class="muted">{row.get("title") or ""}</span></td>'
                         f'<td>{row["status"]}</td><td>{critic_state}</td></tr>')
        lines.append('</table>')
    else:
        lines.append('<p class="muted">No clip batches yet.</p>')
    lines.append('<h2>Release queue</h2>')
    entries = schedule.get('entries') or []
    if entries:
        lines.append('<table><tr><th>Run at</th><th>Platform</th><th>Label</th><th>Status</th></tr>')
        for row in entries:
            lines.append(f'<tr><td>{row.get("run_at")}</td><td>{row.get("platform")}</td>'
                         f'<td>{row.get("label")}</td><td>{row.get("status")}</td></tr>')
        lines.append('</table>')
    else:
        lines.append(f'<p class="muted">No queued release. Next free slot: {schedule.get("next_slot")}</p>')
    cover = value.get('coverage') or {}
    lines.append('<h2>Source coverage</h2>')
    lines.append(f'<p>{cover.get("checked", 0)}/{cover.get("required", 0)} methods checked; '
                 f'{value.get("findings", 0)} dated findings.</p>')
    rows = cover.get('methods') or []
    if rows:
        lines.append('<table><tr><th>Platform</th><th>Method</th><th>Status</th>'
                     '<th>Count</th><th>What was scanned / error</th><th>Gotcha</th></tr>')
        for row in rows:
            detail = row.get('error') or row.get('detail') or ''
            lines.append(f'<tr><td>{row.get("platform")}</td><td>{row.get("method")}</td>'
                         f'<td>{row.get("status")}</td><td>{row.get("count", 0)}</td>'
                         f'<td>{detail}</td><td class="muted">{row.get("gotcha", "")}</td></tr>')
        lines.append('</table>')
    pools = value.get('pools') or []
    acquisition = (pools[-1].get('acquisition') if pools else None) or []
    gaps = [row for row in acquisition if row.get('state') != 'ok']
    lines.append('<h2>Acquisition</h2>')
    if acquisition:
        lines.append(f'<p>{len(gaps)} method(s) have findings but no media in the '
                     f'newest pool. Discovery is not acquisition.</p>')
        lines.append('<table><tr><th>Method</th><th>Findings</th><th>Captured</th>'
                     '<th>Newest finding</th><th>State</th></tr>')
        for row in acquisition:
            css = ' class="bad"' if row.get('state') != 'ok' else ''
            newest = row.get('newest_finding_age_hours')
            newest = f'{newest:.1f} h' if newest is not None else '—'
            lines.append(f'<tr{css}><td>{row.get("method")}</td>'
                         f'<td>{row.get("findings", 0)}</td>'
                         f'<td>{row.get("captured", 0)}</td>'
                         f'<td>{newest}</td>'
                         f'<td>{row.get("state")}</td></tr>')
        lines.append('</table>')
    else:
        lines.append('<p class="muted">No pool has been created yet.</p>')
    failure_summary = value.get('failures') or {}
    lines.append('<h2>Failures</h2>')
    lines.append(f'<p>{failure_summary.get("total", 0)} recorded, '
                 f'{failure_summary.get("unique", 0)} unique, '
                 f'<span class="bad">{failure_summary.get("recurring", 0)} recurring</span>. '
                 f'<span class="muted">{failure_summary.get("path")}</span></p>')
    if value.get('recurring_failures'):
        lines.append('<table><tr><th>Gate</th><th>Code</th><th>Count</th><th>Detail</th></tr>')
        for row in value['recurring_failures']:
            lines.append(f'<tr><td>{row.get("gate")}</td><td>{row.get("code")}</td>'
                         f'<td>{row.get("count")}</td><td>{row.get("detail")}</td></tr>')
        lines.append('</table>')
    lines.append('</body></html>')
    return '\n'.join(lines)


def write(at=None):
    OUT.mkdir(parents=True, exist_ok=True)
    value = snapshot(at)
    (OUT / 'dashboard.json').write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    (OUT / 'dashboard.html').write_text(render_html(value), encoding='utf-8')
    return {'json': str(OUT / 'dashboard.json'), 'html': str(OUT / 'dashboard.html'),
            'episodes': len(value['episodes']), 'pools': len(value['pools']),
            'failures': value['failures']['total']}


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true', help='Write dashboard.html/json')
    args = parser.parse_args()
    print(json.dumps(write() if args.write else snapshot(), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
