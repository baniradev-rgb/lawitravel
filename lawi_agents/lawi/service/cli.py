"""Tiny designer console for the terminal. Works with any httpx-style client, so it is testable."""
import json


def run(argv, client, out=print):
    """Commands: queue | show THREAD | approve THREAD [notes] | reject THREAD [notes] | resolve THREAD
    | reply THREAD TEXT... | leads | retry LEAD_ID.  Returns a process exit code."""
    if not argv:
        out(run.__doc__); return 2
    cmd, args = argv[0], argv[1:]
    def call(method, path, body=None):
        r = client.request(method, path, json=body)
        if r.status_code >= 400:
            out(f'error {r.status_code}: {r.json().get("detail")}'); return None
        return r.json()
    if cmd == 'queue':
        data = call('GET', '/admin/queue')
        if data is None: return 1
        for i in data['items']:
            out(f"{i['kind']:16} {i['thread_id']}  market={i['summary'].get('market')}  flags={i['summary'].get('flags')}  waiting={len(i['summary'].get('waiting_messages', []))}")
        out(f"{len(data['items'])} item(s)"); return 0
    if cmd == 'show' and args:
        d = call('GET', f'/admin/threads/{args[0]}')
        if d is None: return 1
        out(json.dumps(d, indent=2, default=str)); return 0
    if cmd in ('approve', 'reject') and args:
        d = call('POST', f'/admin/threads/{args[0]}/decision', {'designer_approved': cmd == 'approve', 'notes': ' '.join(args[1:])})
        if d is None: return 1
        out(f"{cmd}d: next step = {d['next']}"); return 0
    if cmd == 'resolve' and args:
        d = call('POST', f'/admin/threads/{args[0]}/resolve', {'resolved': True})
        if d is None: return 1
        out(f"resolved: next step = {d['next']}"); return 0
    if cmd == 'reply' and len(args) > 1:
        d = call('POST', f'/admin/threads/{args[0]}/reply', {'text': ' '.join(args[1:])})
        if d is None: return 1
        out(f"delivered = {d['delivered']}"); return 0
    if cmd == 'leads':
        d = call('GET', '/admin/leads')
        if d is None: return 1
        for i in d['items']:
            out(f"{i['lead_id']}  {i['status']:7} operator={i['operator_id']}  dates={i['lead'].get('dates')}")
        out(f"{len(d['items'])} lead(s)"); return 0
    if cmd == 'retry' and args:
        d = call('POST', f'/admin/leads/{args[0]}/retry')
        if d is None: return 1
        out(f"lead {d['status']}"); return 0
    out(run.__doc__); return 2
