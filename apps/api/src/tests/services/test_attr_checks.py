"""The checks on what a page block may store (courses/activities/attr_checks.py)
and what a registered block says when it leaves everything out."""

import pytest

from src.services.courses.activities import attr_checks as c
from src.services.courses.activities.content_nodes import ContentNode


@pytest.mark.parametrize("value, fine", [(1, True), (5, True), (0, False), (6, False), (True, False), ("2", False), (None, False)])
def test_whole_numbers(value, fine):
    assert (c.whole(1, 5)(value) is None) is fine


def test_a_number_may_be_left_out_where_the_block_allows_it():
    assert c.whole(1, 5, null=True)(None) is None


def test_a_block_with_no_text_of_its_own():
    node = ContentNode("spacer", "Spacer", ("height",))
    assert (node.lines({"height": 4}), node.problems({"height": 4}), list(node.strings({"height": 4}))) == ([], [], [])
