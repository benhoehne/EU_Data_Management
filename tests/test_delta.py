from portal_sync.services.delta import DeltaAction, decide


class _Row:
    def __init__(self, source_hash):
        self.source_hash = source_hash


def test_decide_create():
    assert decide(None, "hash") == DeltaAction.CREATE


def test_decide_unchanged():
    assert decide(_Row("hash"), "hash") == DeltaAction.UNCHANGED


def test_decide_update():
    assert decide(_Row("old"), "new") == DeltaAction.UPDATE