from __future__ import annotations

from collections import defaultdict


# Thaumcraft 4.2.3.5 plus the aspect additions present in GTNH 2.9.x.  An edge
# means the compound is directly related to either component in the research
# table. Compatibility entries at the bottom are harmless when an addon is not
# installed because the palette detector never makes them available.
RECIPES: dict[str, tuple[str, str]] = {
    "alienis": ("vacuos", "tenebrae"),
    "arbor": ("aer", "herba"),
    "auram": ("praecantatio", "aer"),
    "bestia": ("motus", "victus"),
    "cognitio": ("ignis", "spiritus"),
    "corpus": ("mortuus", "bestia"),
    "exanimis": ("motus", "mortuus"),
    "fabrico": ("humanus", "instrumentum"),
    "fames": ("victus", "vacuos"),
    "gelum": ("ignis", "perditio"),
    "herba": ("victus", "terra"),
    "humanus": ("bestia", "cognitio"),
    "instrumentum": ("humanus", "ordo"),
    "iter": ("motus", "terra"),
    "limus": ("victus", "aqua"),
    "lucrum": ("humanus", "fames"),
    "lux": ("aer", "ignis"),
    "machina": ("motus", "instrumentum"),
    "messis": ("herba", "humanus"),
    "metallum": ("terra", "vitreus"),
    "meto": ("messis", "instrumentum"),
    "mortuus": ("victus", "perditio"),
    "motus": ("aer", "ordo"),
    "pannus": ("instrumentum", "bestia"),
    "perfodio": ("humanus", "terra"),
    "permutatio": ("perditio", "ordo"),
    "potentia": ("ordo", "ignis"),
    "praecantatio": ("vacuos", "potentia"),
    "sano": ("ordo", "victus"),
    "sensus": ("aer", "spiritus"),
    "spiritus": ("victus", "mortuus"),
    "telum": ("instrumentum", "ignis"),
    "tempestas": ("aer", "aqua"),
    "tenebrae": ("vacuos", "lux"),
    "tutamen": ("instrumentum", "terra"),
    "vacuos": ("aer", "perditio"),
    "venenum": ("aqua", "perditio"),
    "victus": ("aqua", "terra"),
    "vinculum": ("motus", "perditio"),
    "vitium": ("praecantatio", "perditio"),
    "vitreus": ("terra", "ordo"),
    "volatus": ("aer", "motus"),
    # GTNH/addons
    "tempus": ("vacuos", "ordo"),
    "gula": ("fames", "vacuos"),
    "infernus": ("ignis", "praecantatio"),
    "ira": ("telum", "ignis"),
    "luxuria": ("corpus", "fames"),
    "superbia": ("volatus", "vacuos"),
    "desidia": ("vinculum", "spiritus"),
    "invidia": ("sensus", "fames"),
    "electrum": ("potentia", "machina"),
    "magneto": ("metallum", "iter"),
    "nebrisum": ("perfodio", "lucrum"),
    "radio": ("lux", "potentia"),
    "strontio": ("perditio", "cognitio"),
    "terminus": ("lucrum", "alienis"),
    "caelum": ("vitreus", "metallum"),
    "tabernus": ("tutamen", "iter"),
    "aequalitas": ("cognitio", "ordo"),
    "vesania": ("cognitio", "vitium"),
    "primordium": ("vacuos", "motus"),
    "astrum": ("lux", "primordium"),
    "gloria": ("humanus", "iter"),
    # Other addons supported by the pinned detector.
    "tincturem": ("lux", "ordo"),
    "sanctus": ("spiritus", "auram"),
    "exubitor": ("alienis", "mortuus"),
    "mru": ("praecantatio", "potentia"),
    "radiation": ("mru", "motus"),
    "matrix": ("mru", "humanus"),
    "coralos": ("venenum", "aqua"),
    "dreadia": ("venenum", "ignis"),
    "saxum": ("terra", "terra"),
    "granum": ("victus", "ordo"),
}


def relationship_graph() -> dict[str, set[str]]:
    graph: dict[str, set[str]] = defaultdict(set)
    for compound, components in RECIPES.items():
        for component in components:
            if component == compound:
                continue
            graph[compound].add(component)
            graph[component].add(compound)
    return dict(graph)


RELATIONS = relationship_graph()


def related(left: str, right: str) -> bool:
    return right in RELATIONS.get(left, set())

