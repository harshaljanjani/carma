import pytest

from assistant import auth


def test_token_round_trip():
    identity = auth.Identity("user-1", guest=False)
    assert auth.read_token(auth.issue_token(identity)) == identity


def test_expired_and_altered_tokens_are_refused():
    token = auth.issue_token(auth.new_guest())
    head, body, signature = token.split(".")
    for bad in (auth.issue_token(auth.new_guest(), now=1), f"{head}.{body}.{signature[::-1]}", f"{head}.{body}."):
        with pytest.raises(auth.AuthError):
            auth.read_token(bad)


def test_passcodes_are_salted_and_checked():
    first, second = auth.hash_passcode("correct horse"), auth.hash_passcode("correct horse")
    assert first != second
    assert auth.check_passcode("correct horse", first)
    assert not auth.check_passcode("wrong horse", first)
    assert not auth.check_passcode("correct horse", None)
