"""The tool registry and the roles drawn from it (`.docs/agent-runtime.md` section 4): every tool
declares its effects and scope, roles are allow-lists, and nothing can send a message."""

import inspect
import re
from typing import get_args

from app.agents import roles
from app.agents.roles import PLANNER, REGISTRY, REWRITE, SOURCER, WRITER, Role
from app.agents.runtime import Effect, Scope
from app.agents.tools import planner, sourcer, writer


def test_every_tool_is_registered_once_with_effects_and_a_scope() -> None:
    defined = [*planner.TOOLS, *sourcer.TOOLS, *writer.TOOLS]
    assert len({t.name for t in defined}) == len(defined)
    assert set(REGISTRY) == {t.name for t in defined}
    for tool in defined:
        assert tool.effects <= set(get_args(Effect)), tool.name
        assert tool.scope in get_args(Scope), tool.name
        schema = tool.schema()
        assert schema["type"] == "object"
        assert schema.get("additionalProperties") is False


def test_roles_are_sorted_allow_lists() -> None:
    defined = [v for v in vars(roles).values() if isinstance(v, Role)]
    assert {r.name for r in defined} == {"planner", "sourcer", "writer", "rewrite"}
    for role in defined:
        names = [t.name for t in role.tools]
        assert names == sorted(role.allowed)
        assert all(REGISTRY[n] is t for n, t in zip(names, role.tools, strict=True))


def test_the_planner_has_the_tools_of_section_4_1() -> None:
    expected = {
        "read_search",
        "read_pipeline",
        "read_person",
        "read_activity",
        "read_decisions",
        "set_brief_section",
        "set_rules",
        "start_search",
        "pause",
        "resume",
        "close_search",
        "send_now",
        "decide",
        "find_more",
        "rewrite_draft",
        "propose",
        "show_plan",
        "show_people",
        "show_person",
        "show_draft",
        "show_reply",
        "show_stats",
    }
    assert expected <= set(PLANNER.allowed)


def test_workers_have_their_tools_and_no_cards() -> None:
    assert {"search_people", "add_candidates", "import_people", "score"} <= set(SOURCER.allowed)
    assert {"read_thread", "draft_message", "draft_answer", "classify_reply"} <= set(WRITER.allowed)
    # Workers return results to the activity that ran them; only a rewrite inside a chat turn
    # shows cards.
    for role in (SOURCER, WRITER):
        assert not [n for n in role.allowed if n.startswith("show_")], role.name
    assert set(REWRITE.allowed) == {
        "read_thread",
        "draft_message",
        "draft_answer",
        "show_draft",
        "show_reply",
    }


def test_effects_match_what_tools_do() -> None:
    for name, tool in REGISTRY.items():
        if name.startswith("show_"):
            assert tool.effects == frozenset(), name
        if name.startswith("read_"):
            assert tool.effects == {"read"}, name
        if "spend" in tool.effects:
            # Credits belong to a search, so a spending tool needs one in scope.
            assert tool.scope in ("search", "candidate"), name
            assert "external" in tool.effects, name
    assert {"write", "signal"} <= REGISTRY["decide"].effects
    assert REGISTRY["find_more"].effects >= {"signal"}
    assert REGISTRY["search_people"].effects == {"external", "spend"}


def test_no_tool_can_send_a_message() -> None:
    # Send now only asks the person's sequence to send, which runs every send check first.
    assert [n for n in REGISTRY if "send" in n] == ["send_now"]
    assert REGISTRY["send_now"].effects == {"write", "signal"}
    sending = re.compile(r"sending\.(deliver|prepare|send_now|mark_sent)|gmail\.send|\.send\(")
    for module in (planner, sourcer, writer):
        source = inspect.getsource(module)
        assert not sending.search(source), module.__name__
