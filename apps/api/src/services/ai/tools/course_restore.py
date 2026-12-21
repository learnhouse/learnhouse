"""Putting lessons back as they were: the undo of delete_activity (lessons
taken out in the last days) and of page edits (earlier versions), in one call.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlmodel import select

from src.db.courses.activities import Activity, ActivityUpdate
from src.security.rbac import AccessAction, check_resource_access
from src.services.ai.tools import refs
from src.services.ai.tools.base import ActionTier, ToolContext, ToolSpec, require_approval
from src.services.ai.tools.chapters import activity_ref, course_ref
from src.services.ai.tools.content_edit import load_page
from src.services.ai.tools.results import changed
from src.services.courses.activities.activities import update_activity
from src.services.courses.activities.removed import learners_in, remove_activity, restore_activity
from src.services.courses.activities.versioning import restore_activity_version

MAX_LESSONS = 200


class PageVersion(BaseModel):
    activity_uuid: str = Field(..., max_length=100, description="The page (activity_...).")
    version: int = Field(..., ge=1, description="The version to bring back.")
    name: str | None = Field(None, max_length=200, description="Its name then, when it was renamed.")


class RestoreItemsParams(BaseModel):
    course_uuid: str = Field(..., max_length=100, description="The course (course_...).")
    pages: list[PageVersion] = Field(default_factory=list, max_length=MAX_LESSONS, description="Pages to take back to a version.")
    removed: list[str] = Field(default_factory=list, max_length=MAX_LESSONS, description="Deleted lessons to put back (activity_...).")
    added: list[str] = Field(
        default_factory=list, max_length=MAX_LESSONS,
        description="Lessons that were not there then, to take out again (activity_...).",
    )


async def _restore_items(ctx: ToolContext, p: RestoreItemsParams) -> dict[str, Any]:
    if not p.pages and not p.removed and not p.added:
        raise HTTPException(status_code=400, detail="Say which pages or lessons to put back.")
    course = await refs.load(ctx, "course", p.course_uuid)
    await check_resource_access(ctx.request, ctx.db_session, ctx.user, course.course_uuid, AccessAction.UPDATE)
    out_again = (
        await ctx.db_session.execute(
            select(Activity).where(Activity.activity_uuid.in_(p.added), Activity.course_id == course.id)  # type: ignore[attr-defined]
        )
    ).scalars().all() if p.added else []
    if done := await learners_in(ctx.db_session, [a.id for a in out_again]):
        names = ", ".join(f"'{a.name}' ({done[a.id]})" for a in out_again if a.id in done)
        require_approval(ctx, f"Learners already completed {names}.", person=True)
    in_course = {a.activity_uuid for a in out_again}
    here = await course_ref(ctx, course)
    course_uuid = course.course_uuid
    items: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    # What takes this back again.
    back: dict[str, Any] = {"course_uuid": course_uuid, "pages": [], "removed": [], "added": []}
    for uuid in p.added:
        if uuid not in in_course:
            failed.append({"activity_uuid": uuid, "reason": "This lesson is not in this course."})
            continue
        try:
            gone = await remove_activity(ctx.request, uuid, ctx.user, ctx.db_session)
            items.append({"kind": "activity", "uuid": uuid, "name": gone.name, "taken_out": True})
            back["removed"].append(uuid)
        except HTTPException as e:
            failed.append({"activity_uuid": uuid, "reason": str(e.detail)})
    # The order they held: an earlier lesson first gives the later ones their place.
    for uuid in p.removed:
        try:
            activity, _course = await restore_activity(ctx.request, uuid, ctx.org.id, ctx.user, ctx.db_session)
            items.append(await activity_ref(ctx, course_uuid, activity))
            back["added"].append(uuid)
        except HTTPException as e:
            failed.append({"activity_uuid": uuid, "reason": str(e.detail)})
    for page in p.pages:
        try:
            loaded = await load_page(ctx, page.activity_uuid, AccessAction.UPDATE)
            now = {"activity_uuid": page.activity_uuid, "version": loaded.version, "name": loaded.activity.name}
            await restore_activity_version(ctx.request, page.activity_uuid, page.version, ctx.user, ctx.db_session)
            if page.name and page.name != loaded.activity.name:
                await update_activity(ctx.request, ActivityUpdate(name=page.name), page.activity_uuid, ctx.user, ctx.db_session)
            items.append(await loaded.ref(ctx))
            back["pages"].append(now)
        except HTTPException as e:
            failed.append({"activity_uuid": page.activity_uuid, "reason": str(e.detail)})
    out = changed(f"Put back {len(items)} lesson{'s' if len(items) != 1 else ''} in '{here['name']}'.", course=here, items=items)
    if items:
        out["undo"] = {"tool": "restore_course_items", "args": back}
    if failed:
        out["failed"] = failed
    return out


SPECS: list[ToolSpec] = [
    ToolSpec(
        name="restore_course_items",
        title="Put lessons back",
        description=(
            "Undo for a course: put back lessons deleted in the last 30 days (with their content and learners' progress) "
            "and take pages back to an earlier version, in one call. It can be undone itself."
        ),
        params_model=RestoreItemsParams,
        tier=ActionTier.EDIT,
        rights_bucket="activities",
        access_action=AccessAction.UPDATE,
        approval_in_call=True,
        execute=_restore_items,
        target_param="course_uuid",
        target_kind="course",
        summarize=lambda p: f"Put back {len(p.pages) + len(p.removed) + len(p.added)} lessons",
    ),
]
