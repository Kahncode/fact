from tare.plugins.import_graph import cycles, nominate


def test_cycles_are_the_groups_that_reach_one_another() -> None:
    edges = {("a", "b"), ("b", "c"), ("c", "a"), ("c", "d"), ("d", "e"), ("e", "d"), ("f", "f")}

    assert cycles(edges) == [["a", "b", "c"], ["d", "e"]]


def test_removing_the_nominated_breakers_leaves_no_cycle() -> None:
    imports = [("a", "b"), ("b", "c"), ("c", "a"), ("c", "d"), ("d", "c"), ("d", "e")]

    breakers = nominate(["a", "b", "c", "d", "e"], imports)

    assert breakers
    assert cycles(set(imports) - set(breakers)) == []
