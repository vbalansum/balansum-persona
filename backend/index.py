"""Balansum R7.2 live bundle. Deploy only via gateway_entry handlers."""
import base64
import hashlib
import json
import os
import re
import secrets
import uuid

import ydb
import ydb.iam
import brief_rules
import audio_api
import submit_api

PREFIX = "live-brief-"
AMOUNT = 890000
PILOTS = tuple(PREFIX+uuid.uuid5(uuid.NAMESPACE_URL,'balansum.ru/pilot74/'+str(i)).hex for i in (1,2,3))
def price(oid):
    return 10000 if oid in PILOTS else AMOUNT
def rub(oid):
    return '100.00' if oid in PILOTS else '8900.00'
def enabled(oid):
    if oid in PILOTS:
        return os.getenv('PILOT_ENABLED')=='1' and os.getenv('SALES_ENABLED')=='0'
    return os.getenv('SALES_ENABLED')=='1'

FIELDS = {"main", "other", "example", "skill", "detail"}


class ApiError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def response(code, data):
    return {"statusCode": code, "headers": {
        "Content-Type": "application/json; charset=utf-8",
        "Cache-Control": "no-store"
    }, "body": json.dumps(data, ensure_ascii=False)}


def digest(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def uint32(value):
    return ydb.TypedValue(value, ydb.PrimitiveType.Uint32)


def document(value):
    return ydb.TypedValue(json.dumps(value, ensure_ascii=False),
                          ydb.PrimitiveType.JsonDocument)


def run(tx, sql, params):
    with tx.execute(sql, params) as stream:
        return [list(item.rows) for item in stream]


def atomic(pool, callback):
    def operation(session):
        tx = session.transaction(ydb.QuerySerializableReadWrite()).begin()
        try:
            result = callback(tx)
            tx.commit()
            return result
        except Exception:
            try:
                tx.rollback()
            except Exception:
                pass
            raise
    return pool.retry_operation_sync(operation)


def start(pool, order_id=None, token=None):
    order_id = order_id or PREFIX + uuid.uuid4().hex
    token = token or secrets.token_urlsafe(32)
    if not re.fullmatch(r"live-brief-[0-9a-f]{32}", order_id):
        raise ApiError(400, "Invalid test order")
    pool.execute_with_retries("""
        DECLARE $id AS Utf8;
        DECLARE $hash AS Utf8;
        $now = CurrentUtcTimestamp();
        INSERT INTO orders (
            order_id, resume_token_hash, tariff, amount_kopecks,
            status, brief_status, safety_review_required,
            current_question, created_at, updated_at, expires_at
        ) VALUES (
            $id, $hash, 1u, 890000ul, Utf8("draft"),
            Utf8("in_progress"), false, 1u, $now, $now,
            $now + Interval("P1D")
        );
    """, {"$id": order_id, "$hash": digest(token)})
    return {"order_id": order_id, "access_token": token,
            "tariff": 1, "amount_kopecks": AMOUNT,
            "current_question": 1, "expires_in_seconds": 86400}


def auth_args(data):
    order_id = data.get("order_id")
    token = data.get("access_token")
    if not isinstance(order_id, str) or not re.fullmatch(
            r"live-brief-[0-9a-f]{32}", order_id):
        raise ApiError(403, "Access denied")
    if not isinstance(token, str) or not 32 <= len(token) <= 128:
        raise ApiError(403, "Access denied")
    return {"$id": order_id, "$hash": digest(token)}


def authorized(tx, auth):
    results = run(tx, """
        DECLARE $id AS Utf8;
        DECLARE $hash AS Utf8;
        SELECT order_id, client_name, phone, tariff,
            amount_kopecks, status, current_question, audio_consent_at, consent_at, consent_version
        FROM orders
        WHERE order_id = $id
          AND resume_token_hash = $hash
          AND status = Utf8("draft")
          AND expires_at > CurrentUtcTimestamp();
    """, auth)
    if not results[0]:
        raise ApiError(403, "Access denied or order expired")
    return results[0][0]


def snapshot(tx, auth, order):
    results = run(tx, """
        DECLARE $id AS Utf8;
        SELECT question_id, field_id, answer_type,
            text_answer, selected_options, audio_id
        FROM answers WHERE order_id = $id
        ORDER BY question_id, field_id;
    """, {"$id": auth["$id"]})
    audio_rows = run(tx, """
        DECLARE $id AS Utf8;
        SELECT audio_id, status, delete_after > CurrentUtcTimestamp() AS fresh
        FROM audio_files WHERE order_id = $id;
    """, {"$id": auth["$id"]})[0]
    ready_audio = {r.audio_id for r in audio_rows if r.status == "ready" and r.fresh is True}
    answers = []
    for row in results[0]:
        options = row.selected_options
        if isinstance(options, (str, bytes)):
            options = json.loads(options)
        answers.append({"question_id": row.question_id,
                        "field_id": row.field_id,
                        "kind": row.answer_type,
                        "text": row.text_answer,
                        "options": options,
                        "audio_id": row.audio_id,
                        "audio_ready": row.audio_id in ready_audio})
    return {"order_id": order.order_id,
            "client_name": order.client_name, "phone": order.phone,
            "tariff": order.tariff, "amount_kopecks": order.amount_kopecks,
            "status": order.status, "current_question": order.current_question,
            "audio_consent": order.audio_consent_at is not None,
            "consent_version": order.consent_version,
            "answers": answers}


def resume(pool, data):
    auth = auth_args(data)
    return atomic(pool, lambda tx: snapshot(tx, auth, authorized(tx, auth)))


def save_identity(pool, data):
    auth = auth_args(data)
    name, phone = data.get("client_name"), data.get("phone")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
        raise ApiError(400, "Invalid name")
    if not isinstance(phone, str) or len(phone) > 40:
        raise ApiError(400, "Invalid phone")
    phone = re.sub(r"[\s()\-]", "", phone)
    if not re.fullmatch(r"\+?[0-9]{8,15}", phone):
        raise ApiError(400, "Invalid phone")
    def operation(tx):
        authorized(tx, auth)
        run(tx, """
            DECLARE $id AS Utf8;
            DECLARE $name AS Utf8;
            DECLARE $phone AS Utf8;
            UPDATE orders SET client_name = $name, phone = $phone,
                updated_at = CurrentUtcTimestamp()
            WHERE order_id = $id;
        """, {"$id": auth["$id"], "$name": name.strip(), "$phone": phone})
        return {"saved": True}
    return atomic(pool, operation)


def question(value):
    if type(value) is not int or not 1 <= value <= 36:
        raise ApiError(400, "Invalid question_id")
    return value


def save_position(pool, data):
    auth = auth_args(data)
    qid = question(data.get("question_id"))
    def operation(tx):
        authorized(tx, auth)
        run(tx, """
            DECLARE $id AS Utf8;
            DECLARE $qid AS Uint32;
            UPDATE orders SET current_question = $qid,
                updated_at = CurrentUtcTimestamp()
            WHERE order_id = $id;
        """, {"$id": auth["$id"], "$qid": uint32(qid)})
        return {"saved": True, "current_question": qid}
    return atomic(pool, operation)


def save_answer(pool, data):
    auth = auth_args(data)
    qid = question(data.get("question_id"))
    field = data.get("field_id", "main")
    kind = data.get("kind")
    if not isinstance(field, str) or field not in FIELDS:
        raise ApiError(400, "Invalid field_id")
    if kind == "text":
        text = data.get("text")
        if not isinstance(text, str) or len(text) > 8000:
            raise ApiError(400, "Invalid text")
        options = []
    elif kind == "choice":
        options = data.get("options")
        if (not isinstance(options, list) or len(options) > 6
                or any(not isinstance(x, str) or not 1 <= len(x) <= 200 for x in options)
                or len(set(options)) != len(options)):
            raise ApiError(400, "Invalid options")
        text = ""
    else:
        raise ApiError(400, "Invalid answer kind")
    def operation(tx):
        authorized(tx, auth)
        key = {"$id": auth["$id"], "$qid": uint32(qid), "$field": field}
        existing = run(tx, """
            DECLARE $id AS Utf8;
            DECLARE $qid AS Uint32;
            DECLARE $field AS Utf8;
            SELECT audio_id FROM answers WHERE order_id = $id
                AND question_id = $qid AND field_id = $field;
        """, key)[0]
        if existing and existing[0].audio_id is not None:
            raise ApiError(409, "Audio replacement is not enabled in this build")
        params = dict(key, **{"$kind": kind, "$text": text, "$opts": document(options)})
        declarations = """
            DECLARE $id AS Utf8;
            DECLARE $qid AS Uint32;
            DECLARE $field AS Utf8;
            DECLARE $kind AS Utf8;
            DECLARE $text AS Utf8;
            DECLARE $opts AS JsonDocument;
        """
        if existing:
            run(tx, declarations + """
                UPDATE answers SET answer_type = $kind, text_answer = $text,
                    selected_options = $opts, updated_at = CurrentUtcTimestamp()
                WHERE order_id = $id AND question_id = $qid AND field_id = $field;
            """, params)
        else:
            run(tx, declarations + """
                INSERT INTO answers (order_id, question_id, field_id,
                    answer_type, text_answer, selected_options, created_at, updated_at)
                VALUES ($id, $qid, $field, $kind, $text, $opts,
                    CurrentUtcTimestamp(), CurrentUtcTimestamp());
            """, params)
        run(tx, """
            DECLARE $id AS Utf8;
            UPDATE orders SET updated_at = CurrentUtcTimestamp()
            WHERE order_id = $id;
        """, {"$id": auth["$id"]})
        return {"saved": True, "question_id": qid, "field_id": field}
    return atomic(pool, operation)


def dispatch(pool, data, context=None):
    action = data.get("action")
    if action == "start":
        return start(pool)
    if action == "resume":
        return resume(pool, data)
    if action == "save_identity":
        return save_identity(pool, data)
    if action == "save_answer":
        return save_answer(pool, data)
    if action == "save_position":
        return save_position(pool, data)
    if action in ("save_consent", "save_audio", "read_audio", "delete_audio"):
        return audio_api.dispatch(pool, data, context)
    if action in ("submit", "submission_status", "clear_answer"):
        return submit_api.dispatch(pool, data, context)
    if action == "review":
        return brief_rules.review(resume(pool, data))
    raise ApiError(400, "Unknown action")


def cleanup_test(pool, order_id):
    if not re.fullmatch(r"live-brief-[0-9a-f]{32}", order_id):
        raise ValueError("Not a diagnostic order")
    pool.execute_with_retries("""
        DECLARE $id AS Utf8;
        DELETE FROM answers WHERE order_id = $id;
        DELETE FROM orders WHERE order_id = $id;
    """, {"$id": order_id})
    result = pool.execute_with_retries("""
        DECLARE $id AS Utf8;
        SELECT order_id FROM orders WHERE order_id = $id;
        SELECT order_id FROM answers WHERE order_id = $id;
    """, {"$id": order_id})
    return not any(item.rows for item in result)


def blocked(pool, data):
    try:
        dispatch(pool, data)
    except ApiError as exc:
        return exc.code == 403
    return False


def self_test(pool):
    oid = PREFIX + uuid.uuid4().hex
    token = secrets.token_urlsafe(32)
    auth = {"order_id": oid, "access_token": token}
    checks = {k: "NOT_TESTED" for k in (
        "start_order", "identity_saved", "text_saved", "choice_saved",
        "position_restored", "unauthorized_read_blocked",
        "unauthorized_write_blocked", "expired_access_blocked", "test_cleanup")}
    stage = "start_order"
    try:
        created = start(pool, oid, token)
        checks[stage] = "OK" if created["amount_kopecks"] == AMOUNT else "FAIL"
        stage = "identity_saved"
        dispatch(pool, dict(auth, action="save_identity", client_name="Тестовый клиент", phone="+70000000000"))
        snapshot = dispatch(pool, dict(auth, action="resume"))
        checks[stage] = "OK" if (snapshot["client_name"] == "Тестовый клиент" and snapshot["phone"] == "+70000000000") else "FAIL"
        stage = "text_saved"
        dispatch(pool, dict(auth, action="save_answer", question_id=1, kind="text", text="Тест"))
        dispatch(pool, dict(auth, action="save_answer", question_id=1, kind="text", text="Обновлённый тест"))
        snapshot = dispatch(pool, dict(auth, action="resume"))
        checks[stage] = "OK" if len(snapshot["answers"]) == 1 and snapshot["answers"][0]["text"] == "Обновлённый тест" else "FAIL"
        stage = "choice_saved"
        dispatch(pool, dict(auth, action="save_answer", question_id=2, kind="choice", options=["A", "B"]))
        dispatch(pool, dict(auth, action="save_answer", question_id=2, field_id="example", kind="text", text="Пример"))
        snapshot = dispatch(pool, dict(auth, action="resume"))
        answers = {(a["question_id"], a["field_id"]): a for a in snapshot["answers"]}
        checks[stage] = "OK" if answers[(2, "main")]["options"] == ["A", "B"] and answers[(2, "example")]["text"] == "Пример" else "FAIL"
        stage = "position_restored"
        dispatch(pool, dict(auth, action="save_position", question_id=3))
        snapshot = dispatch(pool, dict(auth, action="resume"))
        checks[stage] = "OK" if snapshot["current_question"] == 3 else "FAIL"
        stage = "unauthorized_read_blocked"
        wrong = dict(auth, access_token=secrets.token_urlsafe(32))
        checks[stage] = "OK" if blocked(pool, dict(wrong, action="resume")) else "FAIL"
        stage = "unauthorized_write_blocked"
        denied = blocked(pool, dict(wrong, action="save_answer", question_id=1, kind="text", text="Чужой ответ"))
        snapshot = dispatch(pool, dict(auth, action="resume"))
        checks[stage] = "OK" if denied and snapshot["answers"][0]["text"] == "Обновлённый тест" else "FAIL"
        stage = "expired_access_blocked"
        pool.execute_with_retries("""
            DECLARE $id AS Utf8;
            UPDATE orders SET expires_at = CurrentUtcTimestamp() - Interval("PT1S")
            WHERE order_id = $id;
        """, {"$id": oid})
        checks[stage] = "OK" if (blocked(pool, dict(auth, action="resume")) and blocked(pool, dict(auth, action="save_position", question_id=4))) else "FAIL"
    except Exception as exc:
        checks[stage] = type(exc).__name__
        # Diagnostic response only, generated test values only.
        checks["error_detail"] = str(exc)
    finally:
        try:
            checks["test_cleanup"] = "OK" if cleanup_test(pool, oid) else "FAIL"
        except Exception as exc:
            checks["test_cleanup"] = type(exc).__name__
            checks["cleanup_error_detail"] = str(exc)
    return response(200 if all(v == "OK" for v in checks.values()) else 500, checks)


def self_test_rules(pool):
    checks = brief_rules.self_test()
    oid = PREFIX + uuid.uuid4().hex
    token = secrets.token_urlsafe(32)
    auth = {"order_id": oid, "access_token": token}
    stage = "database_review"
    for k in (stage, "database_safety_review", "review_access_protected", "database_test_cleanup"):
        checks[k] = "NOT_TESTED"
    try:
        start(pool, oid, token)
        fixture = brief_rules.fixture()
        save_identity(pool, dict(auth, client_name=fixture["client_name"], phone=fixture["phone"]))
        for answer in fixture["answers"]:
            save_answer(pool, dict(auth, **answer))
        result = dispatch(pool, dict(auth, action="review"))
        checks[stage] = "OK" if result["ready"] and not result["safety_review_required"] else "FAIL"
        stage = "database_safety_review"
        save_answer(pool, dict(auth, question_id=35, kind="choice", options=[brief_rules.PERSONAL]))
        result = dispatch(pool, dict(auth, action="review"))
        checks[stage] = "OK" if result["ready"] and result["safety_review_required"] and result["personal_discussion"] else "FAIL"
        stage = "review_access_protected"
        wrong = dict(auth, access_token=secrets.token_urlsafe(32), action="review")
        checks[stage] = "OK" if blocked(pool, wrong) else "FAIL"
    except Exception as exc:
        checks[stage] = type(exc).__name__
        checks["error_detail"] = str(exc)
    finally:
        try:
            checks["database_test_cleanup"] = "OK" if cleanup_test(pool, oid) else "FAIL"
        except Exception as exc:
            checks["database_test_cleanup"] = type(exc).__name__
            checks["cleanup_error_detail"] = str(exc)
    return response(200 if all(v == "OK" for v in checks.values()) else 500, checks)


def parse_event(event):
    if isinstance(event, (str, bytes)):
        event = json.loads(event)
    if not isinstance(event, dict):
        raise ApiError(400, "Invalid request")
    if "httpMethod" in event:
        if event["httpMethod"] != "POST":
            raise ApiError(405, "POST required")
        body = event.get("body") or "{}"
        if event.get("isBase64Encoded"):
            body = base64.b64decode(body, validate=True)
        event = json.loads(body) if isinstance(body, (str, bytes)) else body
        if not isinstance(event, dict):
            raise ApiError(400, "Invalid request")
        if event.get("action") in ("self_test", "self_test_rules", "self_test_audio", "self_test_submit"):
            raise ApiError(403, "Diagnostic action disabled over HTTP")
    return event


