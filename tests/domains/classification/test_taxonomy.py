from app.domains.classification.starter_set import STARTER_SET
from app.domains.classification.taxonomy import (
    FAMILIES,
    KEYWORD_KEYS,
    TYPES_BY_KEY,
    family_of,
    is_known_key,
)
from app.domains.invoices.parsing.locales import CATEGORY_KEYS


def test_keys_are_unique_across_families_and_types():
    keys = [f.key for f in FAMILIES] + [t.key for f in FAMILIES for t in f.types]
    assert len(keys) == len(set(keys))


def test_every_parser_keyword_maps_to_a_known_key():
    assert set(KEYWORD_KEYS) == set(CATEGORY_KEYS)
    assert all(is_known_key(key) for key in KEYWORD_KEYS.values())


def test_starter_set_maps_only_known_keys_of_its_own_kind_once():
    seen = []
    for group in STARTER_SET:
        for category in group.categories:
            for key in category.taxonomy_keys:
                assert family_of(key).kind == group.kind, key
                seen.append(key)
    assert len(seen) == len(set(seen))


def test_starter_set_leaves_ambiguous_types_to_each_row():
    mapped = {k for g in STARTER_SET for c in g.categories for k in c.taxonomy_keys}
    ambiguous = {key for key, type_ in TYPES_BY_KEY.items() if type_.ambiguous}
    assert not mapped & ambiguous
