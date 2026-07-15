from thaumcraft_automator.aspects import RELATIONS, related


def test_base_and_gtnh_relationships_are_bidirectional() -> None:
    assert related("aer", "motus")
    assert related("motus", "aer")
    assert related("strontio", "cognitio")
    assert related("cognitio", "strontio")


def test_unrelated_aspects_are_not_adjacent() -> None:
    assert not related("aer", "terra")
    assert "praecantatio" in RELATIONS["auram"]

