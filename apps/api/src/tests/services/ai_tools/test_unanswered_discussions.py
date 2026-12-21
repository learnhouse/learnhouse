"""The unanswered filter of list_discussions, through the full tool pipeline."""

import pytest

from src.db.communities.discussion_comments import DiscussionComment
from src.services.ai.tools import ToolRegistry, communities
from src.tests.services.ai_tools.test_community_library import (  # noqa: F401
    add,
    call,
    community,
    discussion,
    learner_discussion,
    ok,
)
from src.tests.services.ai_tools.test_learner_insights import NOW


@pytest.fixture
def registry():
    r = ToolRegistry()
    r.register_all(communities.SPECS)
    return r


# ─── unanswered discussions ──────────────────────────────────────────────────


async def test_unanswered_discussions(registry, db, org, admin_user, regular_user, discussion, learner_discussion):  # noqa: F811
    async def titles():
        out = ok(await call(registry, db, org, admin_user, "list_discussions", {"unanswered": True}))
        return [d["name"] if "name" in d else d["title"] for d in out["items"]], out["total"]

    def comment(i, author):
        return DiscussionComment(id=i, content="x", discussion_id=2, author_id=author,
                                 comment_uuid=f"discussioncomment_{i}", creation_date=NOW, update_date=NOW)

    assert (await titles())[1] == 2
    await add(db, comment(1, regular_user.id))  # the author adding to their own post
    assert (await titles())[1] == 2
    await add(db, comment(2, admin_user.id))
    assert await titles() == (["Welcome"], 1)
    discussion.is_locked = True
    await add(db, discussion)
    assert (await titles())[1] == 0
