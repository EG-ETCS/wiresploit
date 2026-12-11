"""Session search grammar, shared in behavior with frontend eventSearch.js."""
import re

_ALIASES = {'node': 'node_id', 'event': 'event_type', 'length': 'length_bytes', 'ascii': 'payload'}
_FIELDS = {'payload', 'hex', 'all', 'protocol', 'node_id', 'event_type', 'length_bytes', 'duration', 'timestamp', 'timestamp_ns', 'session_id', 'dut_id', 'payload_hex', 'psf'}


def _terms(query):
    # Only uppercase operators outside quoted text are syntax.
    parts = re.split(r'("(?:[^"\\]|\\.)*"|\s+AND\s+|\s+OR\s+)', query.strip())
    groups, current = [[]], ''
    for part in parts:
        if part.strip() in ('AND', 'OR') and part != part.strip():
            groups[-1].append(current.strip())
            current = ''
            if part.strip() == 'OR':
                groups.append([])
        else:
            current += part
    groups[-1].append(current.strip())
    return groups


def _decode_hex(value):
    clean = re.sub(r'[\s:]', '', str(value or ''))
    if not clean or not re.fullmatch(r'(?:[0-9a-fA-F]{2})+', clean):
        return None
    return bytes.fromhex(clean)


def _value_at(event, field):
    value = event
    parts = field.split('.')
    for i, part in enumerate(parts):
        if not isinstance(value, dict):
            return None
        remaining = '.'.join(parts[i:])
        if remaining in value:
            return value[remaining]
        value = value.get(part)
    return value


def _contains(value, needle):
    if isinstance(value, dict):
        return any(_contains(v, needle) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains(v, needle) for v in value)
    return value is not None and needle in str(value).lower()


def compile_search(query):
    groups = []
    for group in _terms(query):
        clauses = []
        for term in group:
            negate = term.startswith('NOT ')
            if negate:
                term = term[4:].strip()
            match = re.match(r'^([A-Za-z_][\w.]*|):', term, re.ASCII)
            field = (match.group(1).lower() or 'payload') if match else 'payload'
            field = _ALIASES.get(field, field)
            value = term[match.end():].strip() if match else term
            if field not in _FIELDS and not field.startswith('psf.'):
                raise ValueError(f'Unknown search field: {field}')
            if value.startswith('"') and value.endswith('"') and len(value) >= 2:
                value = value[1:-1].replace(r'\"', '"').replace(r'\\', '\\')
            elif '"' in value:
                raise ValueError('Unclosed or misplaced quote')
            if not value:
                raise ValueError('Search condition requires a value')
            if field == 'hex':
                value = _decode_hex(value)
                if value is None:
                    raise ValueError('HEX requires complete byte pairs, e.g. hex:FF AA 01')
            else:
                value = value.lower()
            clauses.append((field, value, negate))
        groups.append(clauses)

    def match_clause(event, field, value):
        if field in ('payload', 'hex'):
            payload = _decode_hex(event.get('payload_hex')) or b''
            return value in payload if field == 'hex' else value in payload.decode('latin1').lower()
        if field == 'all':
            payload = _decode_hex(event.get('payload_hex')) or b''
            return value in payload.decode('latin1').lower() or _contains({k: v for k, v in event.items() if k not in ('id', 'rowNumber', 'isLive', 'late')}, value)
        actual = _value_at(event, field)
        if actual is None:
            return False
        if field in ('psf', 'payload_hex'):
            return _contains(actual, value)
        return str(actual).lower() == value

    return lambda event: any(all(match_clause(event, f, v) != n for f, v, n in group) for group in groups)
