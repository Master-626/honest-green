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
