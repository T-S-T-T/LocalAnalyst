from localanalyst.grounding import ungrounded_numbers


def test_numbers_in_results_are_grounded():
    assert ungrounded_numbers("There were 1,250 crashes.", ["n\n1250"]) == []


def test_missing_number_is_flagged():
    assert ungrounded_numbers("There were 999 crashes.", ["n\n1250"]) == ["999"]


def test_percentages_match_fractions():
    assert ungrounded_numbers("About 35% were at night.", ["share\n0.35"]) == []


def test_numbers_from_the_question_are_allowed():
    assert (
        ungrounded_numbers("In 2019 there were 12.", ["n\n12"], "How many crashes in 2019?") == []
    )


def test_rounding_is_respected():
    assert ungrounded_numbers("The mean was 3.1.", ["mean\n3.14159"]) == []
    assert ungrounded_numbers("The mean was 3.2.", ["mean\n3.14159"]) == ["3.2"]
