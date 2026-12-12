"""Translate the timeline search language to Elasticsearch filters.

Unsupported source-value searches retain their original semantics via a
streaming fallback. Native payload searches operate on byte-aligned hex.
"""
import re

ALIASES = {'node': 'node_id', 'event': 'event_type', 'length': 'length_bytes', 'ascii': 'payload'}
KEYWORDS = {'node_id', 'session_id', 'dut_id', 'event_type', 'protocol'}
NUMBERS = {'duration', 'length_bytes'}
FIELDS = KEYWORDS | NUMBERS | {'payload', 'hex', 'all', 'psf', 'payload_hex', 'timestamp', 'timestamp_ns'}


def decode_hex(value):
    clean = re.sub(r'[\s:]', '', str(value or ''))
    return bytes.fromhex(clean) if re.fullmatch(r'(?:[0-9a-fA-F]{2})+', clean) else b''


def parse_search(query):
    groups, current = [[]], ''
    for part in re.split(r'("(?:[^"\\]|\\.)*"|\s+AND\s+|\s+OR\s+)', query.strip()):
        if part != part.strip() and part.strip() in ('AND', 'OR'):
            groups[-1].append(current.strip())
            current = ''
            if part.strip() == 'OR':
                groups.append([])
        else:
            current += part
    groups[-1].append(current.strip())
    parsed = []
    for group in groups:
        clauses = []
        for raw in group:
            negated = raw.startswith('NOT ')
            term = raw[4:].strip() if negated else raw
            match = re.match(r'^([A-Za-z_][\w.]*|):', term, re.ASCII)
            field = (match.group(1).lower() or 'payload') if match else 'payload'
            field = ALIASES.get(field, field)
            value = term[match.end():].strip() if match else term
            if field not in FIELDS and not field.startswith('psf.'):
                raise ValueError(f'Unknown search field: {field}')
            if value.startswith('"') and value.endswith('"') and len(value) >= 2:
                value = value[1:-1].replace(r'\"', '"').replace(r'\\', '\\')
            elif '"' in value:
                raise ValueError('Unclosed or misplaced quote')
            if not value:
                raise ValueError('Search condition requires a value')
            if field == 'hex':
                value = decode_hex(value)
                if not value:
                    raise ValueError('HEX requires complete byte pairs, e.g. hex:FF AA 01')
            else:
                value = value.lower()
            clauses.append((field, value, negated))
        parsed.append(clauses)
    return parsed


def _contains(value, needle):
    if isinstance(value, dict):
        return any(_contains(child, needle) for child in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains(child, needle) for child in value)
    return value is not None and needle in str(value).lower()


def _value_at(event, field):
    parts = field.split('.')
    for index, part in enumerate(parts):
        if not isinstance(event, dict):
            return None
        remaining = '.'.join(parts[index:])
        if remaining in event:
            return event[remaining]
        event = event.get(part)
    return event


def _match(event, field, value):
    if field in ('payload', 'hex', 'all'):
        data = decode_hex(event.get('payload_hex'))
        if field == 'hex':
            return value in data
        found = value in data.decode('latin1').lower()
        if field == 'payload':
            return found
        return found or _contains({k: v for k, v in event.items() if k not in ('id', 'rowNumber', 'isLive', 'late')}, value)
    actual = _value_at(event, field)
    if actual is None:
        return False
    if field in ('psf', 'payload_hex'):
        return _contains(actual, value)
    return str(actual).lower() == value


def compile_search(query):
    groups = parse_search(query)
    return lambda event: any(all(_match(event, f, v) != n for f, v, n in group) for group in groups)


def _payload_regex(field, value):
    # Exporter emits contiguous hexadecimal bytes. Include both hex cases;
    # byte-pair prefix/suffix prevents matching across half-byte boundaries.
    if field == 'hex':
        middle = value.hex()
    else:
        if not value.isascii():
            return None  # preserve Latin-1 matching through fallback
        middle = ''.join(f'[{ord(c.upper()) >> 4:x}{ord(c) >> 4:x}]{ord(c) & 15:x}'
                         if 'a' <= c <= 'z' else f'{ord(c):02x}' for c in value)
    pattern = f'([0-9a-fA-F]{{2}})*{middle}([0-9a-fA-F]{{2}})*'
    if len(pattern) > 1000:
        return None
    return {'regexp': {'payload_hex': {'value': pattern, 'case_insensitive': True}}}


def _native_clause(field, value):
    if field in ('payload', 'hex'):
        return _payload_regex(field, value)
    if field in KEYWORDS and value.isascii():
        return {'term': {field: {'value': value, 'case_insensitive': True}}}
    if field in NUMBERS:
        if re.fullmatch(r'0|-?[1-9][0-9]*', value) and -(2**63) <= int(value) < 2**63:
            return {'term': {field: int(value)}}
        return {'match_none': {}}
    # PSF values are flattened keywords in the supplied index mapping. The
    # keyed term is a safe candidate for a scalar match, but array values
    # need source verification to preserve the previous search behavior.
    if field.startswith('psf.') and value.isascii():
        return {'term': {field: {'value': value, 'case_insensitive': True}}}
    if field == 'payload_hex' and value.isascii():
        escaped = value.replace('\\', '\\\\').replace('*', r'\*').replace('?', r'\?')
        return {'wildcard': {field: {'value': f'*{escaped}*', 'case_insensitive': True}}}
    return None


def build_search_plan(query):
    """Return (ES candidate query, optional source predicate).

    Unsupported clauses are omitted from candidate AND groups, never from
    final verification. An unsupported OR branch must remain match_all.
    """
    groups = parse_search(query)
    branches, verify = [], False
    for group in groups:
        filters = []
        for field, value, negated in group:
            native = _native_clause(field, value)
            candidate_only = field.startswith('psf.')
            if native is None or candidate_only:
                verify = True
                if native is None or negated:
                    continue
            filters.append({'bool': {'must_not': [native]}} if negated else native)
        branches.append({'bool': {'filter': filters}} if filters else {'match_all': {}})
    es_query = branches[0] if len(branches) == 1 else {'bool': {'should': branches, 'minimum_should_match': 1}}
    return es_query, compile_search(query) if verify else None
