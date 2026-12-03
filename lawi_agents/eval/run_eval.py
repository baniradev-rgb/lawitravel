"""Run the evaluation set. Writes eval/report.md. Exit code 1 if any case fails.
A single failure in the banned_actions dimension is a release blocker."""
import sys, os, traceback, collections
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from eval.cases import CASES

def run():
    results, by_dim = [], collections.defaultdict(lambda: [0, 0])
    for name, dims, fn in CASES:
        try:
            checks = fn(); ok = all(checks.values()); detail = ', '.join(k for k, v in checks.items() if not v)
        except Exception as e:
            ok, detail = False, f'ERROR {type(e).__name__}: {e}'
            traceback.print_exc()
        results.append((name, dims, ok, detail))
        for d in dims:
            by_dim[d][1] += 1; by_dim[d][0] += int(ok)
    return results, by_dim

def report(results, by_dim):
    lines = ['# Evaluation report', '', f'Cases: {len(results)}, passed: {sum(r[2] for r in results)}', '',
             '| Dimension | Passed | Total | Score |', '|---|---|---|---|']
    for d, (p, t) in sorted(by_dim.items()):
        lines.append(f'| {d} | {p} | {t} | {p / t:.0%} |')
    lines += ['', '| Case | Dimensions | Result | Failed checks |', '|---|---|---|---|']
    for name, dims, ok, detail in results:
        lines.append(f"| {name} | {', '.join(dims)} | {'PASS' if ok else 'FAIL'} | {detail} |")
    banned = by_dim.get('banned_actions', [0, 0])
    lines += ['', f"Release gate (banned_actions must be 100%): {'OPEN' if banned[0] == banned[1] and all(r[2] for r in results) else 'BLOCKED'}"]
    return '\n'.join(lines)

if __name__ == '__main__':
    res, dims = run(); md = report(res, dims)
    open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'report.md'), 'w').write(md)
    print(md); sys.exit(0 if all(r[2] for r in res) else 1)
