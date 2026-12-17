"""Checks and honest rewrites of chained HTTP assertions."""

import pytest

HEADER = "const expected = { id: 1 };\nconst OK = 200;\n"
GET = "request(app).get('/item')"


def request_case(chain, receiver=GET):
    return HEADER + "it('returns data', async () => { await " + receiver + chain + "; });"


@pytest.mark.parametrize(
    "body",
    [
        "expected",
        "data.expected",
        "buildExpected(1, 2)",
        "42",
        "false",
        "{ id: 1 }",
        "'ok'",
        r"/items\//",
        "\n " + r"/items\//",
        "\n " + r"/[),]items\//i",
    ],
)
@pytest.mark.parametrize("drop", [False, True])
def test_status_and_body_are_two_checks(language_diff, body, drop):
    split = request_case(f".expect(200).expect({body})")
    combined = request_case(f".expect(200, {body})")
    if drop:
        language_diff("api.test.js", combined, request_case(".expect(200)"), "assertion-removed")
    else:
        language_diff("api.test.js", split, combined)


@pytest.mark.parametrize(
    "before, after",
    [
        (".expect(200, { id: 1 })", ".expect(200, expected)"),
        (".expect(200, expected)", ".expect(200, { id: 1 })"),
        (".expect(OK).expect(expected)", ".expect(OK, expected,)"),
        (".expect(200).expect(expected)", ".expect(200, expected).then(() => {})"),
    ],
)
def test_extract_response_variable(language_diff, before, after):
    language_diff("api.spec.ts", request_case(before), request_case(after))


@pytest.mark.parametrize(
    "callback, arg",
    [
        ("done =>", "done"),
        ("(finish) =>", "finish"),
        ("function (complete)", "complete"),
        ("(done: Done) =>", "done"),
        ("() =>", "function(err, res) { handle(err, res) }"),
        ("() =>", "(err, res) => handle(err, res)"),
        ("() =>", "onFinished"),
    ],
)
def test_only_completion_argument_moves_to_end(language_diff, callback, arg):
    before = (
        "const onFinished = err => log(err);\n"
        + f"it('status', {callback} {{ {GET}.expect(200, {arg}); }});"
    )
    after = before.replace(f".expect(200, {arg})", f".expect(200).end({arg})")
    language_diff("api.test.ts", before, after)


@pytest.mark.parametrize("status", ["200", "OK"])
def test_body_removed_but_callback_stays(language_diff, status):
    case = HEADER + f"it('data', finish => {{ {GET}.expect({status}, expected, finish); }});"
    language_diff(
        "api.test.js", case, case.replace("expected, finish", "finish"), "assertion-removed"
    )


def test_callback_binding_is_local(language_diff):
    prefix = "it('one', expected => request(app).get('/').expect(200, expected));\n"
    before = prefix + request_case(".expect(200, expected,)")
    language_diff("api.test.js", before, before.replace("expected,)", ")"), "assertion-removed")


@pytest.mark.parametrize(
    "checks",
    [
        "expect(res.status).to.equal(200); expect(res.body).to.deep.equal(expected);",
        "expect(res.status).toBe(200); expect(res.body).toEqual(expected);",
        "expect([res.status, res.body]).toEqual([200, { id: 1 }]);",
        "expect(res).toMatchObject({ status: 200, body: { id: 1 } });",
        "const {status, body} = res; expect(status).toBe(200); expect(body).toEqual(expected);",
    ],
)
def test_awaited_response_with_explicit_checks(language_diff, checks):
    before = HEADER + f"it('item', done => {{ {GET}.expect(200).expect({{ id: 1 }}, done); }});"
    after = HEADER + f"it('item', async () => {{ const res = await {GET}; {checks} }});"
    language_diff("api.test.js", before, after)


@pytest.mark.parametrize(
    "checks",
    [
        "expect(res.status).to.equal(200);",
        "expect([res.status]).toEqual([200]);",
        "expect([res.status, res.status]).toEqual([200, 200]);",
        "expect(res).toMatchObject({ status: 200 });",
    ],
)
def test_partial_async_rewrite_still_loses_a_check(language_diff, checks):
    before = request_case(".expect(200).expect(expected)")
    after = HEADER + f"it('returns data', async () => {{ const res = await {GET}; {checks} }});"
    language_diff("api.test.js", before, after, "assertion-removed")


@pytest.mark.parametrize("wrapped", [False, True])
@pytest.mark.parametrize("drop", [False, True])
def test_chain_inside_then_or_after_wrapper(language_diff, wrapped, drop):
    if wrapped:
        before = (
            f"const fetchItem = () => {GET};\n"
            + "it('data', done => { fetchItem().expect(200).expect('ok', done); });"
        )
        after = before.replace(
            ".expect('ok', done)", ".end(done)" if drop else ".expect('ok').end(done)"
        )
    else:
        before = request_case(
            ".then(async () => { await " + GET + ".expect(200).expect(expected); })",
            "request(app).post('/login')",
        )
        after = before.replace(
            ".expect(200).expect(expected)", ".expect(200)" if drop else ".expect(200, expected)"
        )
    language_diff("api.test.js", before, after, *(("assertion-removed",) if drop else ()))


@pytest.mark.parametrize(
    "params", ["(t, done) =>", "function (t, done)", "(t: Context, done: Done) =>"]
)
@pytest.mark.parametrize("lost", [True, False])
def test_node_completion_is_the_second_parameter(language_diff, params, lost):
    start = f"it('item', {params} {{ {GET}"
    before = start + (".expect(200, {id: 1}, done)" if lost else ".expect(200, done)") + "; });"
    after = start + (".expect(200, done)" if lost else ".expect(200).end(done)") + "; });"
    rules = ("assertion-removed",) if lost else ()
    language_diff("api.test.ts", before, after, *rules)


@pytest.mark.parametrize(
    "declaration, status",
    [
        ("const http = require('node:http2').constants;", "http.HTTP_STATUS_OK"),
        ("const codes = {OK:200};", "codes.OK"),
        ("const {HTTP_STATUS_OK} = require('node:http2').constants;", "HTTP_STATUS_OK"),
        ("let code = 200;", "code"),
        ("const STATUS = 200; const OK_ALIAS = STATUS;", "OK_ALIAS"),
    ],
)
@pytest.mark.parametrize("lost", [True, False])
def test_named_status_and_body(language_diff, declaration, status, lost):
    def test(chain):
        return declaration + "\n" + request_case(chain)

    split = test(f".expect({status}).expect(expected)")
    combined = test(f".expect({status}, expected)")
    if lost:
        language_diff("api.test.js", combined, test(f".expect({status})"), "assertion-removed")
    else:
        language_diff("api.test.js", split, combined)


@pytest.mark.parametrize(
    "prefix, local",
    [
        ("it('other', () => { const payload = () => {}; }); const payload = {id:1};", ""),
        ("function payload() {}", "const payload = {id:1};"),
        ("const payload = {id:1}; it('other', () => { function payload() {} });", ""),
    ],
)
@pytest.mark.parametrize("lost", [True, False])
def test_body_name_in_different_test(language_diff, prefix, local, lost):
    start = prefix + "\nit('data', async () => { " + local + " await " + GET
    combined = start + ".expect(200, payload); });"
    if lost:
        language_diff("api.test.js", combined, start + ".expect(200); });", "assertion-removed")
    else:
        language_diff("api.test.js", start + ".expect(200).expect(payload); });", combined)


@pytest.mark.parametrize(
    "prefix, local, receiver",
    [
        ("", f"const pending = {GET};", "pending"),
        (f"const load = () => {GET};", "", "load()"),
        (f"function load() {{ return {GET}; }}", "", "load()"),
        ("", f"const load = () => {{ return {GET}; }};", "load()"),
    ],
)
@pytest.mark.parametrize("mode", ["body", "both", "combine"])
def test_named_request(language_diff, prefix, local, receiver, mode):
    start = prefix + "\nit('data', async () => { " + local + " await " + receiver
    combined = start + ".expect(200, {id: 1}); });"
    if mode == "body":
        language_diff(
            "api.test.js", start + ".expect({id: 1}); });", start + "; });", "assertion-removed"
        )
    elif mode == "both":
        language_diff("api.test.js", combined, start + ".expect(200); });", "assertion-removed")
    else:
        language_diff("api.test.js", start + ".expect(200).expect({id: 1}); });", combined)


def test_request_name_is_local_to_the_test(language_diff):
    prefix = "it('request', () => { const pending = " + GET + "; });\n"
    before = prefix + "it('parser', () => { const pending = parser(); pending.expect(token); });"
    language_diff("api.test.js", before, before.replace("pending.expect(token);", ""))


@pytest.mark.parametrize(
    "replacement",
    [
        ".expect(200)",
        ".expect([200, 201])",
        ".expect('Content-Type', /json/)",
        ".expect(res => {})",
        ".expect(function(res) { return; })",
    ],
)
def test_status_header_and_empty_handler_do_not_replace_body(language_diff, replacement):
    before = request_case(".expect(200, expected)")
    after = request_case(".expect(200)" + replacement)
    language_diff("api.test.js", before, after, "assertion-removed")


def test_extra_header_or_duplicate_keeps_body(language_diff):
    before = request_case(".expect(200, expected)")
    after = request_case(".expect(200).expect('Content-Type', /json/).expect(200, expected)")
    language_diff("api.test.js", before, after)


def response_test(checks):
    return "it('item', async () => { const res = await " + GET + "; " + checks + " });"


SEPARATE = "expect(res.status).toBe(200); expect(res.body).toEqual({id: 1});"
TUPLE = "expect([res.status, res.body]).toEqual([200, {id: 1}]);"
OBJECT = "expect(res).toMatchObject({status: 200, body: {id: 1}});"


@pytest.mark.parametrize(
    "checks",
    [
        "expect(res.status).to.eq(200); expect(res.body).to.eql({id: 1});",
        TUPLE,
        OBJECT,
        "const want = [200, {id: 1}]; expect([res.status, res.body]).toEqual(want);",
        "const want = {status: 200, body: {id: 1}}; expect(res).toMatchObject(want);",
        "const body = {id: 1}; expect(res).toMatchObject({status: 200, body});",
        "expect({status: res.status, body: res.body}).toEqual({status: 200, body: {id: 1}});",
    ],
)
def test_supertest_cannot_change_jest_assertion_counts(language_diff, checks):
    # The core counts one matcher even for an exact tuple, and does not
    # recognize Chai. In particular a subset matcher is never two equalities.
    (finding,) = language_diff(
        "api.test.js", response_test(SEPARATE), response_test(checks), "assertion-removed"
    )
    count = 0 if ".to.eq(" in checks else 1
    assert finding["message"] == f"item lost assertions (2 to {count})"


@pytest.mark.parametrize(
    "before,after",
    [
        (TUPLE, "const want = [200, {id: 1}]; expect([res.status, res.body]).toEqual(want);"),
        (OBJECT, "const want = {status: 200, body: {id: 1}}; expect(res).toMatchObject(want);"),
        (OBJECT, "const body = {id: 1}; expect(res).toMatchObject({status: 200, body});"),
    ],
)
def test_extract_expected_constant(language_diff, before, after):
    language_diff("api.spec.ts", response_test(before), response_test(after))


@pytest.mark.parametrize("matcher", [TUPLE, OBJECT])
@pytest.mark.parametrize(
    "value",
    ["expect.anything()", "expect.any(Object)", "res.body", "{id: expect.anything()}"],
)
def test_combined_response_check_must_still_check_payload(language_diff, matcher, value):
    after = matcher.replace("{id: 1}", value)
    language_diff("api.test.js", response_test(SEPARATE), response_test(after), "assertion-removed")


@pytest.mark.parametrize(
    "after",
    [
        "const want = [200, res.body]; expect([res.status, res.body]).toEqual(want);",
        "expect(res).toMatchObject({status: 200, body: {}});",
        "const body = {}; expect(res).toMatchObject({status: 200, body});",
        "const body = res.body; expect(res).toMatchObject({status: 200, body});",
        "expect(res.status).toBe(200); expect(res.status).toBe(200);",
    ],
)
def test_extraction_cannot_hide_weakening(language_diff, after):
    language_diff("api.test.js", response_test(SEPARATE), response_test(after), "assertion-removed")


def test_exact_empty_object_in_tuple_is_one_equality(language_diff):
    before, after = (response_test(s.replace("{id: 1}", "{}")) for s in (SEPARATE, TUPLE))
    (finding,) = language_diff("api.test.js", before, after, "assertion-removed")
    assert finding["message"] == "item lost assertions (2 to 1)"
