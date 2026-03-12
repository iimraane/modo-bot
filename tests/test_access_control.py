import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from utils import access_control


class DummyRole:
    def __init__(self, role_id: int):
        self.id = role_id


class DummyPerms:
    def __init__(self, administrator=False, manage_guild=False, manage_messages=False, moderate_members=False):
        self.administrator = administrator
        self.manage_guild = manage_guild
        self.manage_messages = manage_messages
        self.moderate_members = moderate_members


class DummyMember:
    def __init__(self, user_id: int, roles=None, perms=None):
        self.id = user_id
        self.roles = roles or []
        self.guild_permissions = perms or DummyPerms()


def test_parse_id_input_extracts_mentions_and_ids():
    raw = "@User 123456789\n<@&987654321> ; 555555"
    assert access_control.parse_id_input(raw) == [123456789, 987654321, 555555]


def test_member_matches_ids_with_roles():
    member = DummyMember(10, roles=[DummyRole(50), DummyRole(60)])
    assert access_control.member_matches_ids(member, [99], [60]) is True
    assert access_control.member_matches_ids(member, [10], []) is True
    assert access_control.member_matches_ids(member, [11], [61]) is False


def test_can_use_action_defaults_to_staff():
    member = DummyMember(10, perms=DummyPerms(manage_messages=True))
    conf = {"access_matrix": {"report_error": {"user_ids": [], "role_ids": []}}}
    assert access_control.can_use_action(member, conf, "report_error") is True


def test_should_ignore_member_checks_user_and_role():
    member = DummyMember(42, roles=[DummyRole(7)])
    assert access_control.should_ignore_member(member, {"excluded_user_ids": {42}, "excluded_role_ids": set()}) is True
    assert access_control.should_ignore_member(member, {"excluded_user_ids": set(), "excluded_role_ids": {7}}) is True
    assert access_control.should_ignore_member(member, {"excluded_user_ids": set(), "excluded_role_ids": {8}}) is False
