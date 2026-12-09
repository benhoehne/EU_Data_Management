from portal_sync.domain.normalizer import Normalizer


def test_key_order_invariant():
    normalizer = Normalizer()
    a = {"title": "X", "status": "A", "nested": {"z": 1, "a": 2}}
    b = {"nested": {"a": 2, "z": 1}, "status": "A", "title": "X"}
    assert normalizer.hash(a) == normalizer.hash(b)


def test_partner_order_invariant():
    normalizer = Normalizer()
    a = {"proposalPartnerList": [
        {"internalId": "1", "name": "A"},
        {"internalId": "2", "name": "B"},
    ]}
    b = {"proposalPartnerList": [
        {"internalId": "2", "name": "B"},
        {"internalId": "1", "name": "A"},
    ]}
    assert normalizer.hash(a) == normalizer.hash(b)


def test_decimal_normalization():
    normalizer = Normalizer()
    assert normalizer.hash({"totalCost": 500000}) == normalizer.hash({"totalCost": "500000.00"})


def test_different_value_changes_hash():
    normalizer = Normalizer()
    assert normalizer.hash({"title": "A"}) != normalizer.hash({"title": "B"})


def test_unordered_tag_lists_invariant():
    normalizer = Normalizer()
    a = {"projectTags": ["tag1", "tag2"]}
    b = {"projectTags": ["tag2", "tag1"]}
    assert normalizer.hash(a) == normalizer.hash(b)