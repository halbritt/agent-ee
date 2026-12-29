"""Strict captured parts proposals and their immutable dependency closure.

A declaration source is an allowlist input, not authenticated owner approval.
Selection and hashes cannot promote an author's declaration to that authority.
"""
import copy
import hashlib
import re
from pathlib import Path

from .candidate import safe_relative
from .catalog import exact_fields, nonempty, strict_json
from .footprint_library import _members, check_assignments, validate_declaration
from .part_selection import selection_check
from .storage import CallReads, identity, read_verified
from .probe_features import is_probe
from .copper_features import is_copper

SCHEMA = 'agent-ee.parts/1'
PREDICATE = 'parts:declared-membership-multiplicity/1'
IDENTITY_FIELDS = ('lib_id', 'footprint', 'lcsc', 'mpn', 'manufacturer')
HAND_FIELDS = ('lib_id', 'footprint', 'value')
LIMIT = ('Declared native membership/multiplicity only. Captured declarations and catalog claims '
         'are not authenticated owner approval, live stock, assembly readiness, datasheet '
         'applicability, component suitability, procurement or hardware acceptance.')


def _path(value):
    nonempty(value)
    if str(safe_relative(value)) != value or '\\' in value:
        raise ValueError('canonical captured path required')
    return value


def _sha(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value):
        raise ValueError('SHA-256 required')
    return value


def _blob(value, locator=False):
    exact_fields(value, ('path', 'sha256', 'locator') if locator else ('path', 'sha256'))
    _path(value['path'])
    _sha(value['sha256'])
    if locator:
        nonempty(value['locator'])


def _validate_generic_sources(document):
    catalog = document['catalog']
    exact_fields(catalog, ('snapshot', 'manifest_sha256', 'database_sha256', 'snapshot_date'))
    _path(catalog['snapshot'])
    _sha(catalog['manifest_sha256'])
    _sha(catalog['database_sha256'])
    nonempty(catalog['snapshot_date'])
    exact_fields(document['selection'], ('requirements', 'result'))
    for blob in document['selection'].values():
        _blob(blob)


def named_selection(part):
    """Explicit record selection (named or external); unknown kinds refuse below."""
    return isinstance(part, dict) and 'selection' in part


def _named_blob(part):
    selection = part['selection']
    return dict(path=selection['part_record'], sha256=selection['part_record_sha256'])


def validate_manifest(document):
    """Validate the complete versioned proposal; no I/O or authority inference."""
    hand = isinstance(document, dict) and document.get('assembly') == 'hand'
    exact_fields(document, ('schema', 'declaration_source', 'catalog', 'selection', 'cad',
                            'property_fields', 'population', 'parts', *(('assembly',) if hand else ())))
    if document['schema'] != SCHEMA:
        raise ValueError('unsupported parts schema; experimental rung records require migration')
    _blob(document['declaration_source'], True)
    if document['population'] != 'native-dnp-optional-only/1':
        raise ValueError('unsupported captured population policy')
    fields = document['property_fields']
    exact_fields(fields, ('lcsc', 'mpn', 'manufacturer'))
    if len(set(nonempty(v) for v in fields.values())) != 3:
        raise ValueError('distinct exact native property fields required')
    if hand and (document['catalog'] is not None or document['selection'] is not None):
        raise ValueError('hand assembly selects parts by value and footprint, without a purchase catalog')
    if document['catalog'] is not None:
        _validate_generic_sources(document)
    elif document['selection'] is not None:
        raise ValueError('catalog and selection must both be null for named-only parts')
    cad_fields = ('manifest', 'assignments', 'members_sha256')
    if isinstance(document['cad'], dict) and 'declarations' in document['cad']:
        cad_fields += ('declarations',)
    exact_fields(document['cad'], cad_fields)
    for name in ('manifest', 'assignments', 'declarations'):
        if name not in document['cad']:
            continue
        _blob(document['cad'][name])
    _sha(document['cad']['members_sha256'])
    parts = document['parts']
    if not isinstance(parts, list) or not parts or len(parts) > 4096:
        raise ValueError('nonempty bounded parts required')
    ids, selectors, selection_ids = set(), set(), set()
    for part in parts:
        if is_probe(part) or is_copper(part):
            if hand:
                raise ValueError('hand assembly requires populated parts with values and footprints')
            from . import probe_features, copper_features
            (copper_features if is_copper(part) else probe_features).validate_part(part)
            if part['id'] in ids:
                raise ValueError('duplicate logical part')
            ids.add(part['id'])
            for selector in part['instances']:
                key = selector['sheet'], selector['reference']
                if key in selectors:
                    raise ValueError('unique sheet/reference selector required')
                selectors.add(key)
            continue
        identity_fields = HAND_FIELDS if hand else IDENTITY_FIELDS
        fields = ('id', 'role', 'required', 'instances', 'selection_id', *identity_fields)
        if not hand:
            fields += ('stock', 'datasheet')
            if named_selection(part):
                fields += ('selection', 'package')
            if isinstance(part, dict) and 'pin_contract' in part:
                fields += ('pin_contract',)
        exact_fields(part, fields)
        if named_selection(part):
            selection = part['selection']
            exact_fields(selection, ('kind', 'lcsc', 'part_record', 'part_record_sha256', 'decision_ref'))
            if selection['kind'] not in ('named', 'external') or selection['lcsc'] != part['lcsc']:
                raise ValueError('named selection kind/LCSC mismatch')
            _blob(_named_blob(part))
            _blob(selection['decision_ref'], True)
            nonempty(part['package'])
            if not isinstance(part['datasheet'], dict) or part['datasheet'].get('status') != 'captured':
                raise ValueError('named part requires a captured datasheet')
        elif not hand and document['catalog'] is None:
            raise ValueError('generic parts require canonical catalog selection')
        if 'pin_contract' in part:
            _blob(part['pin_contract'])
        for field in ('id', 'role', 'selection_id', *identity_fields):
            nonempty(part[field])
        if part['id'] in ids or part['selection_id'] in selection_ids:
            raise ValueError('duplicate logical part or selection allocation')
        ids.add(part['id'])
        selection_ids.add(part['selection_id'])
        if type(part['required']) is not bool:
            raise ValueError('required must be boolean')
        for field in ('lib_id', 'footprint'):
            if part[field].count(':') != 1 or not all(part[field].split(':')):
                raise ValueError('exact library:member identity required')
        if not isinstance(part['instances'], list) or not part['instances']:
            raise ValueError('explicit nonempty instance capacity required')
        for selector in part['instances']:
            exact_fields(selector, ('sheet', 'reference'))
            sheet, ref = nonempty(selector['sheet']), nonempty(selector['reference'])
            if not sheet.startswith('/') or not sheet.endswith('/') or (sheet, ref) in selectors:
                raise ValueError('unique sheet/reference selector required')
            selectors.add((sheet, ref))
        if hand:
            if not part['required']:
                raise ValueError('hand assembly requires a fully populated BOM')
            continue
        external = named_selection(part) and part['selection']['kind'] == 'external'
        if external:
            if part['lcsc'] != 'NO_LCSC' or part['stock'] is not None:
                raise ValueError('external parts require NO_LCSC and unknown stock')
        elif not re.fullmatch('C[1-9][0-9]*', part['lcsc']):
            raise ValueError('exact LCSC required')
        if part['stock'] is not None and (type(part['stock']) is not int or part['stock'] < 0):
            raise ValueError('stock must be historical integer or null')
        sheet = part['datasheet']
        if isinstance(sheet, dict) and 'source_selection' in sheet:
            from .datasheet_selection import validate_ref
            validate_ref(sheet['source_selection'])
        if not isinstance(sheet, dict) or type(sheet.get('required')) is not bool:
            raise ValueError('explicit datasheet obligation required')
        if sheet.get('status') == 'captured':
            fields = ('status', 'required', 'artifact', 'provenance')
            exact_fields(sheet, (*fields, 'source_selection') if 'source_selection' in sheet else fields)
            _blob(sheet['artifact'])
            _blob(sheet['provenance'], True)
        elif sheet.get('status') == 'unavailable':
            exact_fields(sheet, ('status', 'required', 'reason'))
            nonempty(sheet['reason'])
        else:
            raise ValueError('explicit datasheet identity or unavailable reason required')
    return document


def _captured(root, path):
    """Refuse links at every component and all nonregular capture members."""
    import stat
    path = _path(path)
    current = Path(root)
    for component in Path(path).parts:
        current = current / component
        mode = current.lstat().st_mode
        if stat.S_ISLNK(mode):
            raise ValueError('captured dependency is a symlink: ' + path)
    if not stat.S_ISREG(mode):
        raise ValueError('captured dependency is not regular: ' + path)
    return current


def read_captured(root, path, reads=None):
    """Bytes of a capture member under the link/regular-file policy, checked at every call.

    reads, when given, is the calling validation's CallReads (bytes this call already read)."""
    current = _captured(root, path)
    return current.read_bytes() if reads is None else reads.read(current)[0]


def captured_sha256(root, path, reads=None):
    """SHA-256 of a capture member under the same policy as read_captured."""
    return read_verified(_captured(root, path), reads=reads)[1]


def load_manifest(root, path):
    return validate_manifest(strict_json(read_captured(root, path)))


def _read_blob(root, blob, reads=None):
    payload, found = read_verified(_captured(root, blob['path']), blob['sha256'], reads)
    if found != blob['sha256']:
        raise ValueError('captured dependency hash mismatch: ' + blob['path'])
    return payload


def dependency_closure(document, root, reads=None):
    """Validate pins and return every immutable path/hash, excluding candidate CAD.

    Each distinct file is read and hashed once per call (AGENTEE-454): a CallReads is
    created here, or passed by qualify_manifest, and dropped on return; the next call
    rereads everything. Path policy and pins are still checked at every use."""
    reads = CallReads() if reads is None else reads
    validate_manifest(document)
    blobs = [document['declaration_source'], document['cad']['manifest'], document['cad']['assignments']]
    if 'declarations' in document['cad']:
        blobs.append(document['cad']['declarations'])
    if document['selection'] is not None:
        blobs += list(document['selection'].values())
    catalog = document['catalog']
    if catalog is not None:
        blobs += [dict(path=catalog['snapshot'] + '/manifest.json', sha256=catalog['manifest_sha256']),
                  dict(path=catalog['snapshot'] + '/catalog.sqlite3', sha256=catalog['database_sha256'])]
    members = _members(strict_json(_read_blob(root, document['cad']['manifest'], reads)))
    declaration = strict_json(_read_blob(root, document['cad']['assignments'], reads))
    validate_declaration(declaration)
    cad_blobs = [member for _, member in members] + [
        {k: library[k] for k in ('path', 'sha256')} for library in declaration['libraries']]
    if len({m['path'] for m in cad_blobs}) != len(cad_blobs):
        raise ValueError('duplicate CAD member path')
    if identity(sorted(cad_blobs, key=lambda m: m['path'])) != document['cad']['members_sha256']:
        raise ValueError('CAD member closure identity mismatch')
    blobs += cad_blobs
    for part in document['parts']:
        if document.get('assembly') == 'hand':
            continue  # All immutable inputs for these parts are CAD and the declaration.
        if is_probe(part) or is_copper(part):
            feature = part['copper'] if is_copper(part) else part['probe']
            blobs += [feature['symbol'], feature['footprint']]
            continue
        sheet = part['datasheet']
        context = f'part={part["id"]} purchase={part["lcsc"]} instances={part["instances"]}'
        if 'source_selection' in sheet:
            from .datasheet_selection import check_binding, datasheet
            check_binding(root, sheet['source_selection'], sheet['artifact'], sheet['provenance'], context=context,
                          reads=reads)
            _, paths = datasheet(root, part, reads)
            blobs += [dict(path=p, sha256=h) for p, h in paths.items()]
            blobs.append({k: sheet['source_selection'][k] for k in ('path', 'sha256')})
        if named_selection(part):
            from .part_record import qualify_record, qualify_external_record
            record_blob = _named_blob(part)
            record = strict_json(_read_blob(root, record_blob, reads))
            qualifier = qualify_external_record if part['selection']['kind'] == 'external' else qualify_record
            if 'source_selection' in record and sheet.get('source_selection') != record['source_selection']:
                raise ValueError(context + ': manifest must retain part-record source_selection')
            try:
                dependencies = qualifier(record, root, reads)
            except ValueError as exc:
                raise ValueError(context + ': ' + str(exc)) from exc
            blobs += [record_blob, part['selection']['decision_ref']]
            blobs += [dict(path=p, sha256=h) for p, h in dependencies.items()]
        if 'pin_contract' in part:
            blobs.append(part['pin_contract'])
        if part['datasheet']['status'] == 'captured':
            blobs += [part['datasheet']['artifact'], part['datasheet']['provenance']]
    closure = {}
    for blob in blobs:
        _blob(blob, 'locator' in blob)
        _read_blob(root, blob, reads)
        if blob['path'] in closure and closure[blob['path']] != blob['sha256']:
            raise ValueError('contradictory dependency pin')
        closure[blob['path']] = blob['sha256']
    return dict(sorted(closure.items()))


def _catalog_parts(document):
    if document.get('assembly') == 'hand':
        return []
    return [p for p in document['parts'] if not named_selection(p) and not is_probe(p) and not is_copper(p)]


def qualify_manifest(document, root):
    """Rederive selection and captured CAD identities; never authenticate approval."""
    reads = CallReads()
    closure = dependency_closure(document, root, reads)
    generic = _catalog_parts(document)
    selection, choices, quantities = None, {}, {}
    if document['catalog'] is not None:
        requirements = strict_json(_read_blob(root, document['selection']['requirements'], reads))
        expected = strict_json(_read_blob(root, document['selection']['result'], reads))
        catalog = document['catalog']
        # Selection consumes the snapshot bytes the closure verified; the capture-path
        # policy is checked again at this use.
        for name in ('manifest.json', 'catalog.sqlite3'):
            _captured(root, catalog['snapshot'] + '/' + name)
        selection = selection_check(Path(root) / catalog['snapshot'], catalog['manifest_sha256'], requirements,
                                    reads)
        if selection != expected or selection['execution'] != 'ok' or selection['outcome'] != 'pass':
            raise ValueError('canonical captured selection unavailable or differs from rederivation')
        if (selection['snapshot_sha256'] != catalog['database_sha256'] or
                selection['snapshot_date'] != catalog['snapshot_date']):
            raise ValueError('catalog snapshot identity mismatch')
        choices = {p['id']: p['chosen'] for p in selection['parts']}
        quantities = {p['id']: p['quantity_per_board'] for p in requirements['parts']}
    if set(choices) != {p['selection_id'] for p in generic}:
        raise ValueError('selection allocation coverage differs from declared generic parts')
    declaration = strict_json(_read_blob(root, document['cad']['assignments'], reads))
    assignments = {c['reference']: c for c in declaration['components']}
    if set(assignments) != {p['id'] for p in document['parts']}:
        raise ValueError('CAD assignments must name each logical part exactly once')
    missing = []
    for part in document['parts']:
        if any(part[k] != assignments[part['id']][k] for k in ('lib_id', 'footprint')):
            raise ValueError('CAD identity differs from logical part: ' + part['id'])
        if document.get('assembly') == 'hand':
            continue
        if is_probe(part) or is_copper(part):
            from . import probe_features, copper_features
            (copper_features if is_copper(part) else probe_features).qualify(part, root)
            feature = part['copper'] if is_copper(part) else part['probe']
            libraries = [lib for lib in declaration['libraries'] if lib['name'] == part['lib_id'].split(':')[0]]
            if (len(libraries) != 1 or any(libraries[0][k] != feature['symbol'][k]
                                          for k in ('path', 'sha256'))):
                raise ValueError('probe symbol differs from captured CAD assignment')
            cad_members = {lib + ':' + Path(blob['path']).stem: blob for lib, blob in
                           _members(strict_json(_read_blob(root, document['cad']['manifest'], reads)))}
            if cad_members.get(part['footprint']) != feature['footprint']:
                raise ValueError('probe footprint differs from captured CAD assignment')
        elif named_selection(part):
            record = strict_json(_read_blob(root, _named_blob(part), reads))
            if any(part[k] != record[k] for k in ('lcsc', 'mpn', 'manufacturer', 'package', 'stock')):
                raise ValueError('named identity/stock differs from captured part record: ' + part['id'])
            sheet = part['datasheet']
            if (sheet['artifact'] != record['artifact'] or
                    {k: sheet['provenance'][k] for k in ('path', 'sha256')} != record['datasheets'] or
                    sheet['provenance']['locator'] != 'parts[id=' + record['datasheet_id'] + ']'):
                raise ValueError('named datasheet differs from captured part record')
        else:
            row = choices[part['selection_id']]
            if any(part[field] != row[key] for field, key in
                   (('lcsc', 'lcsc'), ('mpn', 'mpn'), ('manufacturer', 'mfr'), ('stock', 'stock'))):
                raise ValueError('declared identity/stock differs from canonical catalog row: ' + part['id'])
            if len(part['instances']) != quantities[part['selection_id']]:
                raise ValueError('instance capacity differs from per-board selection quantity')
        if not is_probe(part) and not is_copper(part) and part['datasheet']['status'] == 'unavailable' and part['datasheet']['required']:
            missing.append(dict(part_id=part['id'], reason=part['datasheet']['reason']))
    cad_manifest = strict_json(_read_blob(root, document['cad']['manifest'], reads))
    # The CAD check consumes exactly the bytes the closure verified in this call.
    captures = {p: _read_blob(root, dict(path=p, sha256=h), reads) for p, h in closure.items()}
    declarations = (strict_json(_read_blob(root, document['cad']['declarations'], reads))
                    if 'declarations' in document['cad'] else None)
    cad = check_assignments(cad_manifest, captures, declaration, native_membership=True,
                            declarations=declarations)
    if cad['execution'] != 'ok' or cad['outcome'] != 'pass' or cad['coverage'] != 'complete':
        raise ValueError('captured CAD assignments unavailable or inconsistent: ' + _cad_problems(cad))
    return dict(dependencies=closure, selection=selection, cad=cad, missing_provenance=missing)


def _cad_problems(cad):
    """Name the cause, so a failed parts stage does not need a separate diagnosis."""
    context = ('reference', 'code', 'footprint', 'lib_id')
    rows = [' '.join((row.get('reference', 'library'), row['code'],
                      *(f'{key}={value}' for key, value in row.items() if key not in context)))
            for row in cad['findings'][:8]]
    if len(cad['findings']) > len(rows):
        rows.append(f"and {len(cad['findings']) - len(rows)} more")
    return '; '.join(rows) or f"execution={cad['execution']} outcome={cad['outcome']} coverage={cad['coverage']}"


def prepare_manifest(proposal, root):
    """Populate historical row claims from canonical selection; return a proposal.

    The caller supplies the explicit declaration source, CAD and datasheet inputs.
    This function creates neither an approval receipt nor approval authority.
    """
    document = copy.deepcopy(proposal)
    generic = _catalog_parts(document)
    if generic:
        catalog = document['catalog']
        requirements = strict_json(_read_blob(root, document['selection']['requirements']))
        selection = selection_check(Path(root) / catalog['snapshot'], catalog['manifest_sha256'], requirements)
        if selection.get('outcome') != 'pass':
            raise ValueError('canonical selection unavailable')
        choices = {p['id']: p['chosen'] for p in selection['parts']}
        for part in generic:
            row = choices[part['selection_id']]
            part.update(lcsc=row['lcsc'], mpn=row['mpn'], manufacturer=row['mfr'], stock=row['stock'])
    qualify_manifest(document, root)
    return document
