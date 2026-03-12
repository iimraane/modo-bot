import pytest
import sys
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from utils.heuristics import is_self_derision, has_target, decide_trigger

def test_is_self_derision():
    assert is_self_derision("je suis con", []) == True
    assert is_self_derision("jsuis nul", []) == True
    assert is_self_derision("je suis vraiment bete de faire ça", []) == True
    assert is_self_derision("tu es nul", []) == False
    assert is_self_derision("je suis nul", [1234]) == False # Si mention, pas de self dérision

def test_has_target():
    assert has_target("tu es nul", []) == True
    assert has_target("vous etes bizarres", []) == True
    assert has_target("je suis là", [1234]) == True # Mention = cible
    assert has_target("c'est vraiment beau", []) == False

def test_decide_trigger_harassment():
    rules_ref = {"gravity": 0.5, "category_thresholds": {"harassment": 0.85}}
    
    # Harassment with a target
    scores = {"harassment": 0.90}
    trigger, cats, _ = decide_trigger(scores, "tu es le pire", [], rules_ref)
    assert trigger == True
    assert "harassment" in cats

    # Harassment without a target (below self-derision threshold of 0.95)
    trigger, cats, _ = decide_trigger(scores, "je me déteste", [], rules_ref)
    assert trigger == False # Pas de target ni de score à 0.95 pour self-derision

    # Self derision high score
    scores = {"harassment": 0.96}
    trigger, cats, _ = decide_trigger(scores, "je suis le plus gros con de la terre", [], rules_ref)
    assert trigger == True

def test_decide_trigger_global():
    rules_ref = {"gravity": 0.5}
    scores = {"sexual": 0.6}
    trigger, cats, _ = decide_trigger(scores, "message suspect", [], rules_ref)
    assert trigger == True
    assert "sexual" in cats
