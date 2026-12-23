"""Auto signal generator: one signal built from the requirements the user picks.

Each timeframe step already produces its own candidates (app.detect / m1_strategy.detect_m1).
This module NEVER changes how a candidate is detected. It only answers one question:

    "at this moment, which symbols have a candidate on EVERY switched-on step,
     all pointing the same way, with the entry step among them?"

The operator chooses, per step, which pattern names count as that step's requirement
(auto['requirements'][frame]) and which step is the entry step (auto['entry']).

Pure functions: no I/O, no threads, no orders.
"""

ARROW = '\u2192'

# Pattern names produced by app.detect() for every frame except M1.
FVG = 'FVG retest'
ORDER_BLOCK = 'Order block retest'
BREAKER_BLOCK = 'Breaker block retest'
KEYLEVEL = 'Keylevel sweep'
INDUCEMENT = 'Structure inducement sweep'
SWING = 'Swing point liquidity sweep'
CRT = 'CRT'
CANDLE_SWEEP = 'Candle high/low sweep'

GENERIC = [FVG, ORDER_BLOCK, BREAKER_BLOCK, KEYLEVEL, INDUCEMENT, SWING, CRT, CANDLE_SWEEP]

# Pattern names produced by m1_strategy.detect_m1():
#   <CHoCH|MSS> + ' + inducement → ' + <breaker block|order block>
M1_OPTIONS = [
    'CHoCH + inducement ' + ARROW + ' breaker block',
    'CHoCH + inducement ' + ARROW + ' order block',
    'MSS + inducement ' + ARROW + ' breaker block',
    'MSS + inducement ' + ARROW + ' order block',
]

MIN_LOT = 0.0
MAX_LOT = 100.0

# How an auto-trade is sized: the lot size typed in the auto panel ('lots'), or the
# risk % of equity already saved in the Trade entry risk-management settings ('risk').
SIZE_MODES = ('lots', 'risk')


def options(frame):
    """Every requirement name a step can be asked for."""
    return list(M1_OPTIONS if frame == 'M1' else GENERIC)


def defaults(frames):
    """A switched-off auto generator whose requirements accept every pattern."""
    frames = list(frames)
    preferred = next((f for f in ('M1', 'M5', 'M15', 'H1', 'H4', 'H8', 'D1') if f in frames), None)
    return {
        'enabled': False,        # auto signal generator on/off
        'entry': preferred,      # which step supplies the entry hit
        'requirements': {tf: options(tf) for tf in frames},
        'auto_trade': False,     # send the order automatically when a signal fires
        'lots': 0.0,             # the lot size the operator typed (0 = not set yet)
        'size_mode': 'lots',     # 'lots' = the typed lot size, 'risk' = trade risk_pct of equity
    }


def cleaned(raw, frames, base=None):
    """Validate an incoming auto-setting dict field by field, never raising.

    A step's requirement list is stored exactly as ticked. An empty list is kept
    empty (it is NOT widened back to every pattern) so an operator who unticks a
    step is not silently given every pattern again after saving.
    """
    frames = list(frames)
    start = defaults(frames) if base is None else (base or {})
    old_req = start.get('requirements') or {}
    out = {
        'enabled': bool(start.get('enabled')),
        'entry': start.get('entry'),
        'requirements': {},
        'auto_trade': bool(start.get('auto_trade')),
        'lots': float(start.get('lots') or 0.0),
        'size_mode': start.get('size_mode') if start.get('size_mode') in SIZE_MODES else 'lots',
    }
    for tf in frames:
        kept = old_req.get(tf)
        if isinstance(kept, (list, tuple)):
            wanted = {str(x) for x in kept}
            out['requirements'][tf] = [name for name in options(tf) if name in wanted]
        else:
            out['requirements'][tf] = options(tf)
    raw = raw if isinstance(raw, dict) else {}
    if 'enabled' in raw:
        out['enabled'] = bool(raw['enabled'])
    if 'auto_trade' in raw:
        out['auto_trade'] = bool(raw['auto_trade'])
    if raw.get('entry') in frames:
        out['entry'] = raw['entry']
    if out.get('entry') not in frames:
        out['entry'] = defaults(frames)['entry']
    if raw.get('size_mode') in SIZE_MODES:
        out['size_mode'] = raw['size_mode']
    if 'lots' in raw:
        try:
            lots = float(raw['lots'])
        except (TypeError, ValueError):
            lots = out['lots']
        if lots != lots:            # NaN
            lots = out['lots']
        out['lots'] = min(max(lots, MIN_LOT), MAX_LOT)
    req = raw.get('requirements')
    if isinstance(req, dict):
        for tf in frames:
            if tf in req and isinstance(req[tf], (list, tuple)):
                wanted = {str(x) for x in req[tf]}
                out['requirements'][tf] = [name for name in options(tf) if name in wanted]
    return out


def step_hits(row, allowed):
    """Hits on one row that satisfy the requirement filter for that step."""
    return [h for h in (row.get('hits') or []) if h.get('pattern') in allowed]


def evaluate(signals, settings, frames):
    """Return the auto signals that satisfy every switched-on step right now.

    signals  the scan matrix rows: {symbol, frame, candle, hits[], skipped?, error?}
    settings the desk settings dict (needs 'steps' and 'auto')
    frames   the ordered timeframe list
    """
    frames = list(frames)
    settings = settings or {}
    steps = settings.get('steps') or {}
    auto = settings.get('auto') or {}
    req = auto.get('requirements') or {}
    on = [tf for tf in frames if steps.get(tf, True)]
    entry = auto.get('entry')
    if not on or entry not in on:
        return []

    by_symbol = {}
    for row in signals or []:
        if not isinstance(row, dict):
            continue
        by_symbol.setdefault(row.get('symbol'), {})[row.get('frame')] = row

    found = []
    for symbol, rows in by_symbol.items():
        if not symbol:
            continue
        picks, blocked = {}, False
        for tf in on:
            row = rows.get(tf)
            if row is None or row.get('skipped') or row.get('error'):
                blocked = True
                break
            # A step with nothing ticked accepts nothing (it blocks the signal)
            # instead of silently widening to every pattern.
            picked = req.get(tf)
            allowed = set(options(tf) if picked is None else picked)
            picks[tf] = step_hits(row, allowed)
        if blocked:
            continue
        for side in ('bullish', 'bearish'):
            if not all(any(h.get('side') == side for h in picks[tf]) for tf in on):
                continue
            chosen = {tf: next(h for h in picks[tf] if h.get('side') == side) for tf in on}
            hit = chosen[entry]
            found.append({
                'key': '|'.join(str(x) for x in (symbol, side, entry, hit.get('pattern'),
                                                 rows[entry].get('candle'))),
                'symbol': symbol,
                'side': side,
                'entry_frame': entry,
                'pattern': hit.get('pattern'),
                'level': hit.get('level'),
                'stop': hit.get('stop'),
                'note': hit.get('note', ''),
                'candle': rows[entry].get('candle'),
                'steps': {tf: {'pattern': chosen[tf].get('pattern'),
                               'level': chosen[tf].get('level'),
                               'candle': rows[tf].get('candle')} for tf in on},
                'steps_on': len(on),
                'alignment': [tf for tf in on],
            })
    return found
