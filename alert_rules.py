"""Per-step alert filter.

The scanner raises an alert whenever a closed candle produces a candidate. This module
lets the operator narrow that down step by step - exactly like the auto signal
generator does - by choosing which pattern names are allowed to alert on each
timeframe. Detection itself is NOT touched: the same candidates are computed, they are
only filtered before an alert is raised or a sound is played.

Pure functions: no I/O, no threads, no orders.
"""
import auto_signal


def options(frame):
    """Every pattern name that step can produce."""
    return auto_signal.options(frame)


def defaults(frames):
    """Filter off (every pattern alerts, the original behaviour) with every box ticked."""
    frames = list(frames)
    return {'filter': False, 'requirements': {tf: options(tf) for tf in frames}}


def cleaned(raw, frames, base=None):
    """Validate an incoming alert-filter setting field by field, never raising."""
    frames = list(frames)
    start = defaults(frames) if base is None else (base or {})
    old = start.get('requirements') or {}
    out = {'filter': bool(start.get('filter')), 'requirements': {}}
    for tf in frames:
        kept = old.get(tf)
        if isinstance(kept, (list, tuple)):
            wanted = {str(x) for x in kept}
            out['requirements'][tf] = [name for name in options(tf) if name in wanted]
        else:
            out['requirements'][tf] = options(tf)
    raw = raw if isinstance(raw, dict) else {}
    if 'filter' in raw:
        out['filter'] = bool(raw['filter'])
    req = raw.get('requirements')
    if isinstance(req, dict):
        for tf in frames:
            if tf in req and isinstance(req[tf], (list, tuple)):
                wanted = {str(x) for x in req[tf]}
                out['requirements'][tf] = [name for name in options(tf) if name in wanted]
    return out


def allows(rule, frame, hit):
    """True when this candidate may raise an alert under the operator's settings."""
    rule = rule if isinstance(rule, dict) else {}
    if not rule.get('filter'):
        return True
    allowed = (rule.get('requirements') or {}).get(frame)
    if allowed is None:
        return True
    return hit.get('pattern') in set(allowed)


def select(rule, frame, hits):
    """The candidates of one step that are allowed to alert."""
    return [h for h in (hits or []) if allows(rule, frame, h)]
