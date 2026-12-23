"""Learning the example phrases takes seconds on a busy computer, and the result is always the same.
So the tests learn each set of examples once."""
import json

from emerus.assistant import understand

_learned = {}
_Real = understand.PhraseModel


def _once(examples, **kw):
    key = json.dumps([examples, kw], sort_keys=True)
    if key not in _learned:
        _learned[key] = _Real(examples, **kw)
    return _learned[key]


understand.PhraseModel = _once
