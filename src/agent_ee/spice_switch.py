"""Stage continuous PSpice switches without clipping their resistance range.

The original model must first pass active_spice's validation. Only this code
can generate behavioral sources. VT/VH switches retain native hysteresis.
"""
import math
import re


_SCALES = {'': 1, 't': 1e12, 'g': 1e9, 'meg': 1e6, 'k': 1e3, 'm': 1e-3,
           'u': 1e-6, 'n': 1e-9, 'p': 1e-12, 'f': 1e-15}
_LITERAL = re.compile(r'([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?)(meg|[tgkmunpf]?)(v|ohms?)?')
_TERMS = re.compile(r'[a-z_]\w*|(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?\w*|\S')
_FIELD = re.compile(r'([a-z]+)\s*=\s*(\{[^{}]*\}|[^\s,{}]+)')
_SEPARATOR = re.compile(r'\s*,\s*|\s+')
_IDENTIFIER = re.compile(r'[a-zA-Z0-9_][a-zA-Z0-9_.+-]*')


def _endpoint(name, text):
    token = text.removeprefix('{').removesuffix('}').strip()
    match = _LITERAL.fullmatch(token)
    if not match:
        # Preserve parameter evaluation in the model's own ngspice scope.
        # Permit only braced, static expressions that passed statement validation.
        if (text.startswith('{') and re.fullmatch(r'[a-z0-9_().,+*/^ \t-]+', token)
                and not re.search(r'\b(?:v|i)\s*\(|\b(?:time|frequency|nan|inf)\b', token)):
            # ngspice ignores unknown trailing letters. Don't let braces turn
            # a mistyped value such as 5foo into five femtoohms.
            for term in _TERMS.finditer(token):
                if term[0][0].isdigit() or term[0].startswith('.'):
                    literal = _LITERAL.fullmatch(term[0])
                    if not literal or not math.isfinite(float(literal[1]) * _SCALES[literal[2]]):
                        raise ValueError(f'invalid numeric term in PSpice VSWITCH {name}')
            return text
        raise ValueError(f'expected a literal or a braced parameter for PSpice VSWITCH {name}')
    if match[3] and match[3][0] != ('v' if name[0] == 'v' else 'o'):
        raise ValueError(f'invalid unit on PSpice VSWITCH {name}')
    value = float(match[1]) * _SCALES[match[2]]
    if not math.isfinite(value) or (name.startswith('r') and value <= 0):
        raise ValueError(f'invalid PSpice VSWITCH {name}')
    return value


def _curve(model):
    """Extract the endpoints of a continuous switch, with PSpice defaults."""
    switch = re.fullmatch(r'vswitch(?=\s|\(|$)(.*)', model, re.I)
    if not switch:
        return None
    body = switch[1].strip().lower()
    if not re.search(r'\bvo(?:n|ff)\s*=', body):
        return None
    if body.startswith('(') and body.endswith(')'):
        body = body[1:-1].strip()
    values = {'ron': 1., 'roff': 1e6, 'von': 1., 'voff': 0.}
    seen = set()
    pos = 0
    while True:
        item = _FIELD.match(body, pos)
        if not item or item[1] not in values or item[1] in seen:
            raise ValueError('expected distinct Ron, Roff, Von and Voff parameters for PSpice VSWITCH')
        seen.add(item[1])
        values[item[1]] = _endpoint(item[1], item[2])
        if item.end() == len(body):
            break
        sep = _SEPARATOR.match(body, item.end())
        if not sep:
            raise ValueError('expected a space or comma between PSpice VSWITCH parameters')
        pos = sep.end()
    von, voff = values['von'], values['voff']
    if isinstance(von, float) and isinstance(voff, float):
        if not math.isfinite(von - voff) or von == voff:
            raise ValueError('PSpice VSWITCH needs distinct finite control thresholds')
    return values


def _parameters(prefix, curve):
    # ngspice evaluates each expression only once per model instance. The
    # logarithms and reciprocal also make invalid parameter values diagnostic.
    terms = ' '.join(f'{prefix}{k}={v}' for k, v in curve.items())
    return (f'.param {terms}\n'
            f'.param {prefix}lon={{ln({prefix}ron)}} {prefix}loff={{ln({prefix}roff)}} '
            f'{prefix}scale={{1/({prefix}von-{prefix}voff)}}\n')


def _branch(parts, prefix, used):
    if len(parts) != 6 or not all(_IDENTIFIER.fullmatch(t) for t in parts):
        raise ValueError('expected a PSpice VSWITCH name, four literal nodes and a model name')
    device, p, n, cp, cn, _ = parts
    branch = f'Bae_{device}'
    load = f'Rae_{device}'
    while load.lower() in used:
        load += '_'
    used.update((branch.lower(), load.lower()))
    # Smoothstep in log resistance, with either polarity or resistance order.
    # Only the normalized control voltage is clipped.
    t = f'max(0,min(1,(v({cp},{cn})-{prefix}voff)*{prefix}scale))'
    power = f'-{prefix}loff+({prefix}loff-{prefix}lon)*{t}*{t}*(3-2*{t})'
    # Preserve the native model's 1 TΩ control input even for a floating driver.
    return (f'{branch} {p} {n} I={{v({p},{n})*exp({power})}}\n'
            f'{load} {cp} {cn} 1e12\n')


def stage_switches(parsed, edits):
    """Resolve local models before globals, including later and included definitions."""
    models, devices, names = {}, [], {}
    reserved = {key for lines in parsed.values() for _, line in lines
                for key in re.findall(r'\baesw\d+_', line.lower())}
    serial = 0
    for path, lines in parsed.items():
        scope = None
        for number, line in lines:
            parts = line.split()
            key = parts[0].lower()
            if key == '.subckt':
                scope = parts[1].lower()
            elif key == '.ends':
                scope = None
            elif key == '.model':
                curve = _curve(line.split(None, 2)[2])
                prefix = None
                if curve:
                    while f'aesw{serial}_' in reserved:
                        serial += 1
                    prefix = f'aesw{serial}_'
                    serial += 1
                    edits[path][number] = f'* Staged logarithmic switch {line}\n' + _parameters(prefix, curve)
                models[scope, parts[1].lower()] = prefix
            elif not key.startswith('.'):
                used = names.setdefault(scope, set())
                if key.startswith('s') and key in used:
                    raise ValueError(f'duplicate switch {parts[0]} in subcircuit {scope}')
                used.add(key)
                if key.startswith('s') and len(parts) >= 6:
                    devices.append((path, number, scope, parts))
    staged = 0
    for path, number, scope, parts in devices:
        name = parts[5].lower()
        prefix = models.get((scope, name), models.get((None, name)))
        if prefix:
            edits[path][number] = _branch(parts, prefix, names[scope])
            staged += 1
    return staged
