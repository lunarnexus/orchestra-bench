"""Shared standalone-line contract for the BENCH_PARENT_DONE completion sentinel.

One rule governs both the settle gate and reporting: the sentinel must be a
standalone line of visible assistant text.
"""

import pytest

from bench.completion import (
    PARENT_DONE_SENTINEL,
    completion_declared,
    completion_declared_in_text,
    visible_assistant_text,
)
from bench.harnesses.pi_rpc import _text_is_doneish
from bench.reporting.orchestra_metrics import _completion_declared, _parent_output

STANDALONE_DECLARATIONS = [
    "BENCH_PARENT_DONE",
    "  BENCH_PARENT_DONE",
    "BENCH_PARENT_DONE   ",
    "\tBENCH_PARENT_DONE\t",
    "All checks pass.\nBENCH_PARENT_DONE",
    "BENCH_PARENT_DONE\nAll checks pass.",
    "Work complete.\n\n  BENCH_PARENT_DONE  \n",
]

NON_DECLARATIONS = [
    "Implementation complete and ready for grading.",
    "The final message must contain BENCH_PARENT_DONE.",
    "Not yet BENCH_PARENT_DONE",
    "Now emit `BENCH_PARENT_DONE` to finish.",
    "`BENCH_PARENT_DONE`",
    "```text\nBENCH_PARENT_DONE\n```",
    "~~~\nBENCH_PARENT_DONE\n~~~",
    "Example:\n```\nBENCH_PARENT_DONE\n```\n> BENCH_PARENT_DONE\nNot yet BENCH_PARENT_DONE",
    "    ```\n    BENCH_PARENT_DONE\n    ```",
    "> BENCH_PARENT_DONE",
    "> BENCH_PARENT_DONE\n> waiting for the reviewer",
    "BENCH_PARENT_DONE.",
    "BENCH_PARENT_DONE now",
    "DONE BENCH_PARENT_DONE",
    "bench_parent_done",
    "Bench Parent Done",
    "bench-parent-done",
    "BENCH PARENT DONE",
]


def assistant_message(content):
    return {"role": "assistant", "content": content}


def text_blocks(*texts):
    return [{"type": "text", "text": text} for text in texts]


@pytest.mark.parametrize("text", STANDALONE_DECLARATIONS)
def test_standalone_sentinel_line_declares_completion(text):
    assert completion_declared_in_text(text) is True


@pytest.mark.parametrize("text", NON_DECLARATIONS)
def test_mentioned_or_variant_sentinel_never_declares_completion(text):
    assert completion_declared_in_text(text) is False


@pytest.mark.parametrize("text", STANDALONE_DECLARATIONS + NON_DECLARATIONS)
def test_gate_and_reporting_use_the_same_rule(text):
    """The harness gate and the reporting metric must never disagree."""
    expected = completion_declared_in_text(text)
    assert _text_is_doneish(text) is expected
    assert _completion_declared(assistant_message(text_blocks(text))) is expected
    assert completion_declared(assistant_message(text_blocks(text))) is expected


def test_sentinel_token_is_shared_constant():
    assert PARENT_DONE_SENTINEL == "BENCH_PARENT_DONE"
    assert completion_declared_in_text(PARENT_DONE_SENTINEL) is True


def test_thinking_and_tool_content_carry_no_completion():
    message = assistant_message([
        {"type": "thinking", "thinking": "BENCH_PARENT_DONE"},
        {"type": "toolCall", "name": "bash", "arguments": {"command": "echo BENCH_PARENT_DONE"}},
        {"type": "text", "text": "Awaiting the reviewer; I will emit the sentinel later."},
    ])

    assert completion_declared(message) is False
    assert _completion_declared(message) is False
    assert visible_assistant_text(message) == "Awaiting the reviewer; I will emit the sentinel later."


def test_tool_result_message_carries_no_completion():
    message = {"role": "toolResult", "content": [{"type": "text", "text": "BENCH_PARENT_DONE"}]}

    assert completion_declared(message) is False
    assert _completion_declared(message) is False


def test_user_sentinel_is_not_an_assistant_completion():
    message = {"role": "user", "content": text_blocks("BENCH_PARENT_DONE")}

    assert completion_declared(message) is False
    assert _completion_declared(message) is False


def test_string_content_and_non_message_values_are_safe():
    assert completion_declared(assistant_message("BENCH_PARENT_DONE")) is True
    assert completion_declared(assistant_message(None)) is False
    assert completion_declared(None) is False
    assert visible_assistant_text(assistant_message(None)) == ""
    assert completion_declared_in_text(None) is False


def test_parent_output_excludes_code_examples_and_quotes():
    message = assistant_message(text_blocks(
        "Summary:\n```\nBENCH_PARENT_DONE\n```\n> BENCH_PARENT_DONE\n`BENCH_PARENT_DONE`\nWork is done."
    ))

    assert _parent_output(message) == "Summary:\n\nWork is done."
    assert _completion_declared(message) is False
