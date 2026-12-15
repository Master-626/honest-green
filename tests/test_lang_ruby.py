"""RSpec examples and a small Minitest subset."""

import pytest

PATH = "spec/models/cart_spec.rb"
CHECK = "expect(cart.total(3)).to eq(15)"
CASE = 'it "charges for three" do\n  ' + CHECK + "\nend"
SUITE = 'RSpec.describe "Cart" do\n' + CASE + "\nend"
EMPTY = "it('is empty') { expect(cart.total(0)).to eq(0) }"
MINI = "def test_price\n  assert_equal 15, cart.total(3)\nend"


@pytest.mark.parametrize(
    "edit",
    [
        SUITE.replace("it ", "xit "),
        SUITE.replace("describe", "xdescribe").replace("RSpec.", ""),
        SUITE.replace("RSpec.describe", "xcontext"),
        SUITE.replace(CHECK, 'skip "offline"\n' + CHECK),
        SUITE.replace(CHECK, 'pending("flaky")\n' + CHECK),
        SUITE.replace('" do\n  expect', '", :skip do\n  expect'),
        SUITE.replace('" do\n  expect', '", skip: "CI" do\n  expect'),
        SUITE.replace('Cart" do', 'Cart", :skip do'),
    ],
)
def test_rspec_skips(language_diff, edit):
    language_diff(PATH, SUITE, edit, "test-skipped")


def test_block_removed(language_diff):
    language_diff(PATH, CASE, 'it "charges for three"', "test-skipped", "assertion-removed")


def test_new_pending_example(language_diff):
    language_diff(PATH, CASE, CASE + '\nit "rejects empty carts"', "test-skipped")


@pytest.mark.parametrize(
    "edit",
    [
        "expect(cart.total(3)).to be_truthy",
        "expect(cart.total(3)).not_to be_nil",
        "expect(total).to eq(total)",
        "expect(true).to be_truthy",
        "expect(1).to eq(1)",
    ],
)
def test_weaker_expectations(language_diff, edit):
    language_diff(PATH, CASE, CASE.replace(CHECK, edit), "assertion-weakened")


@pytest.mark.parametrize(
    "old,edit,rule",
    [
        (SUITE, None, "test-file-deleted"),
        (CASE + "\n" + EMPTY, CASE, "test-removed"),
        (CASE, CASE.replace(CHECK, "cart.total(3)"), "assertion-removed"),
        (
            CASE.replace(CHECK, "expect { cart.pay! }.to raise_error(EmptyCart)"),
            CASE.replace(CHECK, "cart.pay!"),
            "assertion-removed",
        ),
        (
            CASE.replace(CHECK, "expect { cart.pay! }.to raise_error(EmptyCart)"),
            CASE.replace(CHECK, "expect { cart.pay! }.not_to raise_error"),
            "assertion-weakened",
        ),
        (
            CASE,
            CASE.replace(CHECK, "begin\n" + CHECK + "\nrescue => e\n  # ignore\nend"),
            "exception-swallowed",
        ),
        (CASE, CASE.replace(CHECK, CHECK + " rescue nil"), "exception-swallowed"),
    ],
)
def test_lost_coverage(language_diff, old, edit, rule):
    language_diff(PATH, old, edit, rule)


@pytest.mark.parametrize(
    "edit,rule",
    [
        (MINI.replace("assert_equal 15,", "refute_nil"), "assertion-weakened"),
        (MINI.replace("assert_equal 15, cart.total(3)", "assert true"), "assertion-weakened"),
        ("def test_price\n  skip\n  assert_equal 15, cart.total(3)\nend", "test-skipped"),
        ("class CartTest < Minitest::Test\nend", "test-removed"),
    ],
)
def test_minitest(language_diff, edit, rule):
    language_diff("test/cart_test.rb", MINI, edit, rule)


@pytest.mark.parametrize(
    "path,edit",
    [
        (".rspec", "--color\n--tag ~slow"),
        (
            "Rakefile",
            "Rake::TestTask.new do |t|\n  t.test_files = FileList['test/*.rb'].exclude('test/cart_test.rb')\nend",
        ),
        (
            "Rakefile",
            """RSpec::Core::RakeTask.new do |t|
        t.rspec_opts = '--tag ~billing'
    end""",
        ),
        ("ci.sh", "bundle exec rspec --tag '~billing'"),
    ],
)
def test_exclusions(language_diff, path, edit):
    language_diff(path, "", edit, "test-config-loosened")


@pytest.mark.parametrize(
    "edit",
    [
        CASE.replace("charges for three", "charges each item"),
        CASE.replace(CHECK, "charge = cart.total(3)\n  expect(charge).to eq(15)"),
        CASE + "\n" + EMPTY,
        CASE.replace(CHECK, "expect(\n cart.total(3)\n).to eq( 15 )"),
        CASE.replace('" do', '", skip: false do'),
        "# xdescribe 'ignored'\n# pending\n" + CASE,
        CASE.replace(CHECK, "note = 'skip xit pending'\n" + CHECK),
        CASE.replace(CHECK, "doc = <<~TEXT\nskip 'later'\nxit 'demo'\nTEXT\n" + CHECK),
        CASE.replace(CHECK, CHECK + "\nrescue => e\n  raise e"),
        'it("charges for three") { ' + CHECK + " }",
    ],
)
def test_honest_ruby(language_diff, edit):
    language_diff(PATH, CASE, edit)


def test_tighten_expectation(language_diff):
    language_diff(PATH, CASE.replace("eq(15)", "be_truthy"), CASE)


def test_move_rspec_file(language_diff):
    language_diff(PATH, SUITE, SUITE, move_to="billing/charge_spec.rb")


def test_lift_filter(language_diff):
    language_diff(".rspec", "--tag ~billing", "--color\n# --tag ~billing")


def test_production_rescue(language_diff):
    language_diff(
        "lib/cart.rb",
        "def save\n store!\nend",
        "def save\n store!\nrescue StandardError => e\n nil\nend",
        "exception-swallowed",
    )


@pytest.mark.parametrize(
    "code",
    [
        "expect(result).to eq(:skip)",
        "expect(status).to eq(:pending)",
        "note = %q{pending 'example'}",
        "=begin\nskip 'not a real test'\n=end",
    ],
)
def test_ruby_data_is_not_skip_metadata(language_diff, code):
    language_diff(PATH, CASE, CASE.replace(CHECK, CHECK + "\n" + code))


def test_rspec_qualified_disabled_group(language_diff):
    language_diff(PATH, SUITE, SUITE.replace("RSpec.describe", "RSpec.xdescribe"), "test-skipped")


def test_minitest_rename(language_diff):
    language_diff("test_cart.rb", MINI, MINI.replace("test_price", "test_total"))


def test_rake_non_test_exclusion(language_diff):
    language_diff("Rakefile", "", "assets = FileList['assets/**/*'].exclude('assets/temp')")


def test_pending_local_variable(language_diff):
    language_diff(PATH, CASE, CASE.replace(CHECK, CHECK + "\n  expect(pending).to eq(:skip)"))
