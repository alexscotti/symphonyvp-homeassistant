"""The box's checks on a controller page, copied from symphonyvp src/vpapi/vpapi.py
(MENU_* constants, _menu_text, _menu_number, _menu_scalar, menu_row, menu_page), so
the fake box refuses what the real one refuses. Keep in step with the box."""

import re

MENU_NAME = re.compile(r'[A-Za-z0-9_.-]{1,64}')      # owner and page names
MENU_LANG = re.compile(r'[A-Za-z]{2,8}([_-][A-Za-z0-9]{1,8})*')
MENU_ROW_TYPES = ('choice', 'number', 'info', 'door', 'action')
MENU_ROWS_MAX = 100
MENU_OPTIONS_MAX = 1000
MENU_TEXT_MAX = 120
MENU_PENDING = (5, 1, 60)


def _menu_text(v, what, empty=True):
    if v is None and empty:
        return None
    if not isinstance(v, str) or len(v) > MENU_TEXT_MAX or (not empty and not v.strip()):
        raise ValueError(f'{what}: text, up to {MENU_TEXT_MAX} characters')
    return v


def _menu_number(v, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f'{what}: a number')
    return v


def _menu_scalar(v, what):
    if v is not None and (isinstance(v, (dict, list)) or (isinstance(v, str) and len(v) > 1000)):
        raise ValueError(f'{what}: a string, number, true/false or null')
    return v


def menu_row(r):
    """A page's row, checked: only the fields the box knows are kept."""
    if not isinstance(r, dict):
        raise ValueError('a row is an object')
    rid = r.get('id')
    if not isinstance(rid, str) or not 1 <= len(rid) <= 128:
        raise ValueError('row id: 1 to 128 characters')
    typ = r.get('type')
    if typ not in MENU_ROW_TYPES:
        raise ValueError(f'row {rid}: type is one of {", ".join(MENU_ROW_TYPES)}')
    enabled = r.get('enabled', True)
    if not isinstance(enabled, bool):
        raise ValueError(f'row {rid}: enabled is true or false')
    out = {'id': rid, 'type': typ, 'label': _menu_text(r.get('label') or '', f'row {rid}: label') or '',
           'enabled': enabled,
           'note': _menu_text(r.get('note'), f'row {rid}: note') or None}
    if typ in ('choice', 'number', 'info'):
        out['value'] = _menu_scalar(r.get('value'), f'row {rid}: value')
        out['value_label'] = _menu_text(r.get('value_label'), f'row {rid}: value_label')
    if typ == 'choice':
        opts = r.get('options')
        if not isinstance(opts, list) or not 1 <= len(opts) <= MENU_OPTIONS_MAX:
            raise ValueError(f'row {rid}: options, 1 to {MENU_OPTIONS_MAX} of {{"value", "label"}}')
        out['options'] = []
        for o in opts:
            if not isinstance(o, dict) or 'value' not in o:
                raise ValueError(f'row {rid}: an option is {{"value", "label"}}')
            out['options'].append({'value': _menu_scalar(o['value'], f'row {rid}: option value'),
                                   'label': _menu_text(o.get('label', str(o['value'])), f'row {rid}: option label',
                                                       empty=False)})
    elif typ == 'number':
        lo, hi = _menu_number(r.get('min'), f'row {rid}: min'), _menu_number(r.get('max'), f'row {rid}: max')
        st = _menu_number(r.get('step', 1), f'row {rid}: step')
        if lo > hi or st <= 0:
            raise ValueError(f'row {rid}: min <= max, and step above 0')
        out.update(min=lo, max=hi, step=st, unit=_menu_text(r.get('unit'), f'row {rid}: unit') or '',
                   value=_menu_number(r.get('value'), f'row {rid}: value'))
    elif typ == 'door':
        if not isinstance(r.get('page'), str) or not MENU_NAME.fullmatch(r['page']):
            raise ValueError(f'row {rid}: page, the page the door opens (1-64 of A-Z a-z 0-9 _ . -)')
        out['page'] = r['page']
    elif typ == 'action':
        out['confirm'] = _menu_text(r.get('confirm'), f'row {rid}: confirm') or None
    return out


def menu_page(name, body):
    """A page as PUT, checked. Fields the box does not know are left out."""
    if not MENU_NAME.fullmatch(str(name)):
        raise ValueError('page: 1-64 of A-Z a-z 0-9 _ . -')
    if not isinstance(body, dict):
        raise ValueError('a page is an object')
    lang = body.get('lang', 'en') or 'en'
    if not isinstance(lang, str) or not MENU_LANG.fullmatch(lang):
        raise ValueError('lang: a language tag (en, ru, es, zh, ja, ...)')
    root = body.get('root', False)
    if not isinstance(root, bool):
        raise ValueError('root: true or false')
    pending_s = body.get('pending_s', MENU_PENDING[0])
    if isinstance(pending_s, bool) or not isinstance(pending_s, (int, float)) \
            or not MENU_PENDING[1] <= pending_s <= MENU_PENDING[2]:
        raise ValueError(f'pending_s: {MENU_PENDING[1]} to {MENU_PENDING[2]}')
    ack = body.get('ack', 0)
    if ack is None:
        ack = 0
    if isinstance(ack, bool) or not isinstance(ack, int) or ack < 0:
        raise ValueError('ack: the seq of the last change the page answers (0: none)')
    rows = body.get('rows', [])
    if not isinstance(rows, list) or len(rows) > MENU_ROWS_MAX:
        raise ValueError(f'rows: a list, up to {MENU_ROWS_MAX}')
    rows = [menu_row(r) for r in rows]
    if len({r['id'] for r in rows}) != len(rows):
        raise ValueError('row ids repeat')
    message = body.get('message')
    if message is not None and (not isinstance(message, str) or len(message) > 200):
        raise ValueError('message: one line, up to 200 characters')
    title = body.get('title', name)
    return {'title': _menu_text(title, 'title', empty=False), 'lang': lang, 'root': root, 'rows': rows,
            'pending_s': pending_s, 'ack': ack, 'message': (message or '').strip() or None}


