import pytest
from src.gpa.agent.validators import validate_message, validate_decision_text


def test_invented_number_fails():
    allowed = {"25", "75%", "48"}
    text = "Your share is 25% and you have 48 hours left."
    assert validate_message(text, allowed)

    text_with_invented = "Your share is 25% and you have 999 hours left."
    assert not validate_message(text_with_invented, allowed)


def test_known_numbers_pass():
    allowed = {"33.5", "60%", "12"}
    text = "You need 12 more hours. Your share is 33.5 of the work."
    assert validate_message(text, allowed)


def test_small_integers_allowed():
    allowed = {"50"}
    text = "You are 1 member behind and need 2 more commits."
    assert validate_message(text, allowed)


def test_refuse_text_with_grant_phrase_fails():
    assert not validate_decision_text("I'll give you 12 hours extended!", "refuse")
    assert not validate_decision_text("granted! you now have more time", "refuse")


def test_refuse_text_clean_passes():
    assert validate_decision_text("Unfortunately I cannot grant more time right now.", "refuse")


def test_grant_text_must_contain_hours():
    assert validate_decision_text("You have been granted 12 hours.", "grant", granted_hours=12)
    assert not validate_decision_text("Sure, good luck!", "grant", granted_hours=12)


def test_counter_text_must_contain_hours():
    assert validate_decision_text("I can offer you 5 hours extension.", "counter", granted_hours=5)
    assert not validate_decision_text("I can offer some time.", "counter", granted_hours=5)
