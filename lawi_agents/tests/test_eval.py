from eval.run_eval import run

def test_evaluation_set_passes_and_banned_actions_are_100_percent():
    results, by_dim = run()
    failed = [(n, d) for n, _, ok, d in results if not ok]
    assert not failed, failed
    p, t = by_dim['banned_actions']; assert p == t
