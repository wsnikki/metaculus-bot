import pytest

from bot import aggregate, calibrate, config


# ---------------------------------------------------------------- pooling

def test_pool_binary_is_the_mean_in_log_odds():
    assert aggregate.pool_binary([0.5, 0.5, 0.5]) == pytest.approx(0.5)
    assert aggregate.pool_binary([0.2, 0.8]) == pytest.approx(0.5)
    assert aggregate.pool_binary([0.9, 0.9, 0.9]) == pytest.approx(0.9)
    # One confident answer pulls further than a plain average would: 0.5, 0.5, 0.99 averages to 0.66.
    assert aggregate.pool_binary([0.5, 0.5, 0.99]) == pytest.approx(0.822, abs=0.001)


def test_pool_binary_refuses_nothing_and_certainty():
    with pytest.raises(ValueError):
        aggregate.pool_binary([])
    with pytest.raises(ValueError):
        aggregate.pool_binary([0.4, 1.0])


def test_pool_options_and_cdfs():
    pooled = aggregate.pool_options([{"A": 0.6, "B": 0.4}, {"B": 0.8, "A": 0.2}])
    assert pooled == pytest.approx({"A": 0.4, "B": 0.6})
    with pytest.raises(ValueError):
        aggregate.pool_options([{"A": 1.0}, {"B": 1.0}])
    assert aggregate.pool_cdfs([[0.0, 0.2, 1.0], [0.0, 0.6, 1.0]]) == pytest.approx([0.0, 0.4, 1.0])
    with pytest.raises(ValueError):
        aggregate.pool_cdfs([[0.0, 1.0], [0.0, 0.5, 1.0]])


# ---------------------------------------------------------------- rule 1: no reason, no move

def test_small_or_cited_moves_are_kept():
    assert calibrate.anchor_binary(0.35, 0.30, cited=False) == (0.35, None)
    assert calibrate.anchor_binary(0.80, 0.30, cited=True) == (0.80, None)
    assert calibrate.anchor_binary(0.80, None, cited=False) == (0.80, None)


def test_uncited_move_is_pulled_halfway_back():
    used, note = calibrate.anchor_binary(0.80, 0.30, cited=False)
    assert 0.30 < used < 0.80
    assert used == pytest.approx(aggregate.pool_binary([0.80, 0.30]))
    assert "no cited evidence" in note


def test_a_single_answer_is_never_certain():
    assert calibrate.anchor_binary(1.0, None, cited=True)[0] == config.ANSWER_RANGE[1]
    assert calibrate.anchor_binary(0.0, None, cited=True)[0] == config.ANSWER_RANGE[0]


def test_uncited_option_move_is_halved():
    base = {"A": 0.5, "B": 0.3, "C": 0.2}
    answer = {"A": 0.9, "B": 0.05, "C": 0.05}
    used, note = calibrate.anchor_options(answer, base, cited=False)
    assert used == pytest.approx({"A": 0.7, "B": 0.175, "C": 0.125})
    assert sum(used.values()) == pytest.approx(1.0) and note
    assert calibrate.anchor_options(answer, base, cited=True) == (answer, None)
    assert calibrate.anchor_options(answer, None, cited=False) == (answer, None)


# ---------------------------------------------------------------- rule 2: no extreme without evidence

def test_extreme_needs_agreement_and_citations():
    low, high = config.FINAL_RANGE
    # All three far out and two cite evidence: the wider range applies.
    assert calibrate.final_binary(0.985, [0.98, 0.99, 0.985], [True, True, False], True)[0] == pytest.approx(0.985)
    # Only one cites evidence: limited.
    final, notes = calibrate.final_binary(0.985, [0.98, 0.99, 0.985], [True, False, False], True)
    assert final == high and "limited" in notes[0]
    # One answer is not on the far side: limited.
    assert calibrate.final_binary(0.98, [0.99, 0.99, 0.80], [True, True, True], True)[0] == high
    assert calibrate.final_binary(0.012, [0.01, 0.02, 0.01], [True, False, False], True)[0] == low


def test_no_evidence_means_a_narrower_range():
    low, high = config.NO_EVIDENCE_RANGE
    assert calibrate.final_binary(0.99, [0.99, 0.99, 0.99], [False, False, False], False)[0] == high
    assert calibrate.final_binary(0.01, [0.01, 0.01, 0.01], [False, False, False], False)[0] == low
    assert calibrate.final_binary(0.40, [0.4, 0.4, 0.4], [False, False, False], False) == (0.40, [])


def test_even_the_widest_range_is_inside_what_metaculus_accepts():
    for low, high in (config.ANSWER_RANGE, config.FINAL_RANGE, config.EVIDENCED_RANGE, config.NO_EVIDENCE_RANGE):
        assert 0.001 <= low < high <= 0.999


# ---------------------------------------------------------------- rule 3: nothing is impossible

def test_options_get_a_floor_and_the_favourite_a_cap():
    shares, notes = calibrate.final_options({"A": 0.995, "B": 0.005, "C": 0.0}, has_evidence=True)
    assert sum(shares.values()) == pytest.approx(1.0)
    assert min(shares.values()) >= config.OPTION_FLOOR - 1e-12
    assert shares["A"] == pytest.approx(config.FINAL_RANGE[1])
    assert len(notes) == 2
    untouched, notes = calibrate.final_options({"A": 0.5, "B": 0.3, "C": 0.2}, has_evidence=True)
    assert untouched == pytest.approx({"A": 0.5, "B": 0.3, "C": 0.2}) and notes == []


def test_option_floor_shrinks_when_there_are_many_options():
    names = [f"option {i}" for i in range(80)]
    shares, _ = calibrate.final_options({name: (1.0 if i == 0 else 0.0) for i, name in enumerate(names)}, True)
    assert sum(shares.values()) == pytest.approx(1.0)
    assert all(share > 0 for share in shares.values())


def test_widen_cdf_keeps_ends_and_order_and_fattens_tails():
    cdf = [0.0, 0.0, 0.0, 0.5, 1.0, 1.0, 1.0]
    wide, note = calibrate.widen_cdf(cdf, has_evidence=True)
    assert wide[0] == 0.0 and wide[-1] == pytest.approx(1.0)
    assert all(later > earlier for earlier, later in zip(wide, wide[1:]))
    assert wide[1] == pytest.approx(config.TAIL_WEIGHT / 6)
    wider, _ = calibrate.widen_cdf(cdf, has_evidence=False)
    assert wider[1] > wide[1]
    open_ended, _ = calibrate.widen_cdf([0.02, 0.5, 0.97], has_evidence=True)
    assert open_ended[0] == pytest.approx(0.02) and open_ended[-1] == pytest.approx(0.97)
