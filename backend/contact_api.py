"""Balansum R7.2 live bundle. Deploy only via gateway_entry handlers."""
import re
import secrets
import unicodedata


def normalize_contact(method, value):
    if not isinstance(method, str) or method not in (
            'telegram', 'whatsapp', 'max', 'vk', 'other'):
        raise ValueError('Invalid contact method')
    if not isinstance(value, str) or len(value) > 300:
        raise ValueError('Invalid contact')
    value = value.strip()
    if not value or any(unicodedata.category(ch).startswith('C') for ch in value):
        raise ValueError('Invalid contact')
    if method == 'telegram' and re.fullmatch(r'@[A-Za-z][A-Za-z0-9_]{4,31}', value):
        return value
    if method in ('telegram', 'whatsapp', 'max'):
        phone = re.sub(r'[ ()\-]', '', value)
        if not re.fullmatch(r'\+?[0-9]{8,15}', phone):
            raise ValueError('Enter a phone number or supported username')
        return phone
    if method == 'vk':
        match = re.fullmatch(r'(?:https://)?(?:www\.)?(?:vk\.com|vk\.ru)/([A-Za-z0-9_.]{1,64})/?', value, flags=re.IGNORECASE)
        if not match:
            raise ValueError('Invalid VK profile link')
        return 'https://vk.com/' + match.group(1)
    return value


def authorized_paid(tx, auth):
    import index as c
    rows = c.run(tx, '''DECLARE $id AS Utf8; DECLARE $hash AS Utf8;
        SELECT order_id, phone, contact_method, contact_details, status,
            brief_status, paid_at, amount_kopecks, submitted_at
        FROM orders WHERE order_id=$id AND resume_token_hash=$hash;''', auth)[0]
    if not rows:
        raise c.ApiError(403, 'Access denied')
    order = rows[0]
    if (order.status != 'paid' or order.paid_at is None or
            order.submitted_at is None or order.amount_kopecks != c.price(auth['$id'])):
        raise c.ApiError(409, 'Confirmed payment required')
    payments = c.run(tx, '''DECLARE $id AS Utf8;
        SELECT status, paid_at, amount_kopecks, currency, yookassa_payment_id
        FROM payments WHERE order_id=$id;''', {'$id': auth['$id']})[0]
    if len(payments) != 1:
        raise c.ApiError(409, 'Payment record requires review')
    p = payments[0]
    if (p.status != 'succeeded' or p.paid_at is None or
            p.amount_kopecks != c.price(auth['$id']) or p.currency != 'RUB' or not p.yookassa_payment_id):
        raise c.ApiError(409, 'Confirmed payment required')
    return order


def public_contact(order):
    return {'order_id': order.order_id, 'paid': True,
            'contact_method': order.contact_method,
            'contact_details': order.contact_details,
            'contact_saved': bool(order.contact_method and order.contact_details)}


def read_contact(pool, data):
    import index as c
    auth = c.auth_args(data)
    return c.atomic(pool, lambda tx: public_contact(authorized_paid(tx, auth)))


def save_contact(pool, data):
    import index as c
    auth = c.auth_args(data)
    method = data.get('contact_method')
    try:
        value = normalize_contact(method, data.get('contact_details'))
    except ValueError as e:
        raise c.ApiError(400, str(e)) from None
    def op(tx):
        authorized_paid(tx, auth)
        c.run(tx, '''DECLARE $id AS Utf8; DECLARE $method AS Utf8; DECLARE $details AS Utf8;
            UPDATE orders SET contact_method=$method, contact_details=$details,
                updated_at=CurrentUtcTimestamp() WHERE order_id=$id;''',
            {'$id': auth['$id'], '$method': method, '$details': value})
        return public_contact(authorized_paid(tx, auth))
    return c.atomic(pool, op)


def self_test(pool, auth, verify_payment):
    import index as c
    names = ('payment_verified', 'unpaid_contact_blocked', 'unauthorized_read',
             'unauthorized_write', 'invalid_contact_blocked', 'telegram_username_saved',
             'telegram_phone_saved', 'contact_updated', 'contact_restored',
             'original_phone_preserved', 'paid_order_preserved', 'test_cleanup')
    checks = dict.fromkeys(names, 'NOT_TESTED')
    stage = names[0]
    draft = None
    def mark(ok):
        checks[stage] = 'OK' if ok else 'FAIL'
    def denied(fn, code):
        try:
            fn()
        except c.ApiError as e:
            return e.code == code
        return False
    def state():
        return c.atomic(pool, lambda tx: authorized_paid(tx, c.auth_args(auth)))
    def put(method, contact, credentials=auth):
        return save_contact(pool, dict(credentials, contact_method=method, contact_details=contact))
    try:
        payment = verify_payment(pool, auth)
        if not (payment.get('paid') is True and payment.get('test') is True and payment.get('status') == 'succeeded'):
            raise c.ApiError(409, 'Complete the diagnostic payment first')
        original = state()
        mark(True)
        stage = 'unpaid_contact_blocked'
        draft = c.start(pool)
        draft_auth = {k: draft[k] for k in ('order_id', 'access_token')}
        a = denied(lambda: put('telegram', '@balansum_test_contact', draft_auth), 409)
        pool.execute_with_retries('''DECLARE $id AS Utf8;
            UPDATE orders SET status=Utf8("awaiting_payment") WHERE order_id=$id;''',
            {'$id': draft['order_id']})
        b = denied(lambda: put('telegram', '@balansum_test_contact', draft_auth), 409)
        mark(a and b and denied(lambda: read_contact(pool, draft_auth), 409))
        wrong = dict(auth, access_token=secrets.token_urlsafe(32))
        stage = 'unauthorized_read'
        mark(denied(lambda: read_contact(pool, wrong), 403))
        stage = 'unauthorized_write'
        mark(denied(lambda: put('telegram', '@balansum_test_contact', wrong), 403))
        stage = 'invalid_contact_blocked'
        mark(all(denied(lambda m=m,v=v: put(m,v), 400) for m,v in (
            ('telegram',''), ('telegram','@x'), ('telegram','abc'),
            ('vk','https://example.com/abc'), ('unknown','12345678900'))))
        stage = 'telegram_username_saved'
        mark(put('telegram','@balansum_test_contact')['contact_details'] == '@balansum_test_contact')
        stage = 'telegram_phone_saved'
        mark(put('telegram','+7 (000) 000-00-01')['contact_details'] == '+70000000001')
        stage = 'contact_updated'
        w = put('whatsapp','+70000000002')
        mark(w['contact_method'] == 'whatsapp' and w['contact_details'] == '+70000000002')
        stage = 'contact_restored'
        final = put('telegram','@balansum_test_contact')
        mark(read_contact(pool,auth) == final and final['contact_saved'])
        stage = 'original_phone_preserved'
        after = state()
        mark(original.phone is not None and original.phone == after.phone)
        stage = 'paid_order_preserved'
        mark(after.status == 'paid' and after.paid_at == original.paid_at and after.brief_status == original.brief_status)
    except c.ApiError as e:
        checks[stage] = 'FAIL'
        checks['error_detail'] = e.message
    except Exception as e:
        checks[stage] = type(e).__name__
        checks['error_detail'] = str(e)
    finally:
        if draft is not None:
            try:
                checks['test_cleanup'] = 'OK' if c.cleanup_test(pool, draft['order_id']) else 'FAIL'
            except Exception as e:
                checks['test_cleanup'] = type(e).__name__
                checks['cleanup_error'] = str(e)
    ok = all(v == 'OK' for v in checks.values())
    return c.response(200 if ok else 500, {'checks': checks, 'paid_test_order_preserved': True})
