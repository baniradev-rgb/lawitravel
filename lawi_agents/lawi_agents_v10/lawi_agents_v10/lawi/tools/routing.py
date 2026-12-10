from ..mock.supplier import SupplierMock

def route_matrix(supplier: SupplierMock, origin, dest, mode):
    """Authoritative transfer time (hours). The planner must use this, not its own estimate."""
    return supplier.get_transfer(origin, dest, mode)['hours']

def flight_connection_check(legs, min_buffer_domestic=60, min_buffer_international=90):
    """legs: list of dicts with mode, international (bool), connection_buffer_min.
    Returns list of problems (empty if fine)."""
    problems = []
    for prev, cur in zip(legs, legs[1:]):
        if prev['mode'] == 'flight' and cur['mode'] == 'flight':
            need = min_buffer_international if (prev.get('international') or cur.get('international')) else min_buffer_domestic
            if cur.get('connection_buffer_min', 0) < need:
                problems.append(f"connection {prev['to']}->{cur['to']} has {cur.get('connection_buffer_min', 0)} min, needs {need}")
    return problems
