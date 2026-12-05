import pytest

from market_arena.llm.pricing import TokenUsage, load_price_table

HAIKU = "claude-haiku-5-5"
SONNET = "claude-sonnet-5-5"


def write_table(tmp_path, body):
    path = tmp_path / "prices.toml"
    path.write_text('as_of = "2026-01-01"\nsource = "test"\n' + body, encoding="utf-8")
    return path


TIER = "input = 1.0\noutput = 2.0\ncache_write_5m = 1.25\ncache_write_1h = 2.0\ncache_read = 0.1\n"


def test_shipped_table_has_both_project_models_and_its_provenance():
    table = load_price_table()
    assert {HAIKU, SONNET} <= set(table.models)
    assert table.as_of and table.source.startswith("https://")


def test_cost_adds_each_token_category_at_its_own_rate():
    table = load_price_table()
    usage = TokenUsage(
        input_tokens=1_000, output_tokens=500, cache_read_tokens=4_000, cache_write_tokens=2_000
    )
    # Haiku 5.5, short prompt: 0.10 in, 0.50 out, 0.01 read, 0.125 write (5m) per MTok.
    expected = (1_000 * 0.10 + 500 * 0.50 + 4_000 * 0.01 + 2_000 * 0.125) / 1e6
    assert table.cost(HAIKU, usage, "5m") == pytest.approx(expected)


def test_one_hour_cache_writes_cost_more():
    table = load_price_table()
    usage = TokenUsage(input_tokens=0, output_tokens=0, cache_write_tokens=1_000_000)
    assert table.cost(SONNET, usage, "5m") == pytest.approx(2.50)
    assert table.cost(SONNET, usage, "1h") == pytest.approx(4.00)


def test_sonnet_cache_reads_are_a_twentieth_of_input():
    table = load_price_table()
    assert table.cost(SONNET, TokenUsage(0, 0, cache_read_tokens=1_000_000), "5m") == (
        pytest.approx(0.10)
    )


def test_haiku_long_prompts_are_billed_on_the_higher_tier():
    table = load_price_table()
    at_limit = TokenUsage(input_tokens=100_000, output_tokens=1_000)
    over = TokenUsage(input_tokens=100_001, output_tokens=1_000)
    assert table.cost(HAIKU, at_limit, "5m") == pytest.approx((100_000 * 0.10 + 1_000 * 0.50) / 1e6)
    assert table.cost(HAIKU, over, "5m") == pytest.approx((100_001 * 0.50 + 1_000 * 2.50) / 1e6)


def test_prompt_length_for_tiering_includes_cached_tokens():
    table = load_price_table()
    usage = TokenUsage(input_tokens=1, output_tokens=0, cache_read_tokens=100_000)
    assert usage.prompt_tokens == 100_001
    assert table.tier(HAIKU, usage.prompt_tokens).input == 0.50


def test_worst_case_is_never_below_the_real_cost():
    table = load_price_table()
    for usage in (
        TokenUsage(800, 300),
        TokenUsage(100, 300, cache_read_tokens=700),
        TokenUsage(100, 300, cache_write_tokens=700),
        TokenUsage(99_000, 300, cache_write_tokens=1_000),
    ):
        for model in (HAIKU, SONNET):
            for ttl in ("5m", "1h"):
                bound = table.worst_case_cost(model, usage.prompt_tokens, 300, ttl)
                assert bound >= table.cost(model, usage, ttl)


def test_worst_case_uses_the_tier_the_longest_prompt_could_reach():
    table = load_price_table()
    assert table.worst_case_cost(HAIKU, 100_001, 0, "5m") == pytest.approx(100_001 * 0.625 / 1e6)


def test_unknown_model_is_an_error_naming_the_fix():
    with pytest.raises(ValueError, match="prices.toml"):
        load_price_table().tier("claude-nonexistent", 10)


def test_a_custom_table_can_be_loaded_from_a_path(tmp_path):
    path = write_table(tmp_path, '[[models."m".tiers]]\n' + TIER)
    table = load_price_table(path)
    assert table.cost("m", TokenUsage(1_000_000, 1_000_000), "5m") == pytest.approx(3.0)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ('[models."m"]\n', "at least one"),
        ('[[models."m".tiers]]\ninput = 1.0\n', "missing"),
        ('[[models."m".tiers]]\n' + TIER.replace("input = 1.0", "input = -1.0"), "negative"),
        ('[[models."m".tiers]]\nmax_prompt_tokens = 10\n' + TIER, "last tier"),
        ('[[models."m".tiers]]\n' + TIER + '[[models."m".tiers]]\n' + TIER, "only the last"),
        (
            '[[models."m".tiers]]\nmax_prompt_tokens = 10\n'
            + TIER
            + '[[models."m".tiers]]\nmax_prompt_tokens = 5\n'
            + TIER
            + '[[models."m".tiers]]\n'
            + TIER,
            "increasing",
        ),
        (
            '[[models."m".tiers]]\nmax_prompt_tokens = 10\n'
            + TIER
            + '[[models."m".tiers]]\n'
            + TIER.replace("output = 2.0", "output = 1.0"),
            "must not fall",
        ),
    ],
)
def test_malformed_tables_are_refused(tmp_path, body, message):
    with pytest.raises(ValueError, match=message):
        load_price_table(write_table(tmp_path, body))
