import math

from digitaltwins.models import BerExperimentRequest

Unit = BerExperimentRequest.Unit
Start = BerExperimentRequest.Start

_BER_CONTROL_MODES = {'amp', 'watt'}
_BER_REGEN_MODES = {'instant', 'next'}
# The setpoint range of each unit and control mode, as BER gave them (2026-12-11; the
# 7 kW unit's amp range confirmed 2026-12-15). Every Unit needs an entry here and in
# UNIT_PARTS (a test checks it). The request form and the documentation page show these
# ranges (setpoint_ranges below).
SETPOINT_RANGES = {
    Unit.BER_14KW: {'amp': (7.5, 145), 'watt': (2000, 16000)},
    Unit.CEDER_7KW: {'amp': (7.5, 145), 'watt': (2000, 9000)},
}
# How the form's unit control names each unit: site, then rating in a lighter weight.
UNIT_PARTS = {
    Unit.BER_14KW: ('BER', '14 kW'),
    Unit.CEDER_7KW: ('CEDER', '7 kW'),
}
_BER_MAX_DURATION_SECONDS = 28_800  # 8 hours


def _number(value):
    """7.5 stays 7.5, 2000.0 is shown as 2000."""
    return int(value) if float(value).is_integer() else value


def _shown(value):
    """A bound as the pages show it: thousands split by a narrow no-break space (2 000)."""
    return f'{_number(value):,}'.replace(',', ' ')


def setpoint_ranges():
    """The ranges of every unit for the pages: [{value, label, site, rating, amp, watt}],
    with site and rating from UNIT_PARTS ("BER", "14 kW") and amp and watt as "lo–hi"."""
    return [
        {
            'value': unit.value,
            'label': unit.label,
            **dict(zip(('site', 'rating'), UNIT_PARTS[unit])),
            **{mode: f'{_shown(lo)}–{_shown(hi)}' for mode, (lo, hi) in SETPOINT_RANGES[unit].items()},
        }
        for unit in Unit
    ]


def validate_ber_submission(body):
    """The request form's submission: {"unit", "start", "experiment"}.

    Returns ({'unit', 'start', 'experiment'}, None) or (None, error message)."""
    if not isinstance(body, dict) or set(body) != {'unit', 'start', 'experiment'}:
        return None, 'Choose the electrolyzer unit and the start condition, and upload an experiment file.'
    unit, start = body['unit'], body['start']
    if not isinstance(unit, str) or unit not in Unit.values:
        return None, 'Choose the electrolyzer unit the experiment runs on.'
    if not isinstance(start, str) or start not in Start.values:
        return None, 'Choose a cold or a hot start.'
    experiment, error = validate_ber_experiment(body['experiment'], unit)
    if error:
        return None, error
    return {'unit': unit, 'start': start, 'experiment': experiment}, None


def validate_ber_experiment(body, unit):
    if not isinstance(body, list) or not body:
        return None, 'Experiment JSON must be a non-empty array of command objects.'

    control_mode = None
    control_mode_set = False
    regen_mode_set = False
    last_time = None
    cleaned = []

    for i, item in enumerate(body):
        if not isinstance(item, dict) or set(item) != {'time', 'command', 'value'}:
            return None, f'Command at index {i} must be an object with time, command and value.'

        time = item.get('time')
        # isfinite: json.loads accepts NaN/Infinity, and NaN slips past every comparison
        # below, then fails in Postgres (jsonb rejects it).
        if not isinstance(time, (int, float)) or isinstance(time, bool) or not math.isfinite(time) or time < 0:
            return None, f'Command at index {i} has an invalid time value.'
        if last_time is not None and time <= last_time:
            return None, 'Command times must be strictly increasing.'
        last_time = time

        command = item.get('command')
        value = item.get('value')

        if command == 'set_control_mode':
            if not isinstance(value, str) or value not in _BER_CONTROL_MODES:
                return None, f'Invalid control mode "{value}" at index {i}.'
            control_mode = value
            control_mode_set = True
        elif command == 'set_regen_mode':
            if not isinstance(value, str) or value not in _BER_REGEN_MODES:
                return None, f'Invalid regeneration mode "{value}" at index {i}.'
            regen_mode_set = True
        elif command == 'change_setpoint':
            if control_mode is None:
                return None, f'"change_setpoint" at index {i} requires a control mode to be set first.'
            try:
                numeric_value = float(value)
            except (TypeError, ValueError):
                return None, f'Setpoint at index {i} must be numeric.'
            lo, hi = SETPOINT_RANGES[unit][control_mode]
            # not (lo <= x <= hi) is also true for NaN ("nan" as a string), which float() accepts
            if not (lo <= numeric_value <= hi):
                return None, (
                    f'Setpoint {_number(numeric_value) if math.isfinite(numeric_value) else value} at index {i} '
                    f'is out of range for {control_mode} mode on the {Unit(unit).label} unit '
                    f'({_number(lo)}-{_number(hi)}).'
                )
        else:
            return None, f'Unknown command "{command}" at index {i}.'

        cleaned.append({'time': time, 'command': command, 'value': value})

    if not control_mode_set or not regen_mode_set:
        return None, 'The experiment must set both a control mode and a regeneration mode.'

    if last_time > _BER_MAX_DURATION_SECONDS:
        return None, f'Total experiment duration must not exceed {_BER_MAX_DURATION_SECONDS} seconds (8 hours).'

    return cleaned, None
