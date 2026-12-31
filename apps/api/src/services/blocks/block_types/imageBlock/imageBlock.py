from datetime import datetime
from uuid import uuid4
from src.db.organizations import Organization
from fastapi import HTTPException, status, UploadFile, Request
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.db.courses.activities import Activity
from src.db.courses.blocks import Block, BlockRead, BlockTypeEnum
from src.db.courses.courses import Course
from src.db.users import AnonymousUser, PublicUser
from src.security.org_auth import is_org_member, enforce_org_mfa
from src.security.rbac import check_resource_access, AccessAction
from src.services.courses.activities.access import verify_activity_reader_access
from src.services.blocks.utils.upload_files import upload_file_and_return_file_object
from src.services.content_index import index_activity


async def create_image_block(
    request: Request, image_file: UploadFile, activity_uuid: str, db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser = None,
):
    statement = select(Activity).where(Activity.activity_uuid == activity_uuid)
    activity = (await db_session.execute(statement)).scalars().first()

    if not activity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Activity not found"
        )

    block_type = "imageBlock"

    # get org_uuid
    statement = select(Organization).where(Organization.id == activity.org_id)
    org = (await db_session.execute(statement)).scalars().first()

    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found"
        )

    # get course
    statement = select(Course).where(Course.id == activity.course_id)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Course not found"
        )

    # Require authentication and always enforce UPDATE access. current_user
    # defaults to None, so a guarded check would silently fail open for any
    # caller that omits it; reject None explicitly and let check_resource_access
    # deny anonymous/unauthorized users.
    if current_user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.UPDATE)

    # get block id
    block_uuid = str(f"block_{uuid4()}")

    block_data = await upload_file_and_return_file_object(
        request,
        image_file,
        activity_uuid,
        block_uuid,
        ["jpg", "jpeg", "png", "gif", "webp"],
        block_type,
        org.org_uuid,
        str(course.course_uuid),
    )

    # create block
    block = Block(
        activity_id=activity.id if activity.id else 0,
        block_type=BlockTypeEnum.BLOCK_IMAGE,
        content=block_data.model_dump(),
        org_id=org.id if org.id else 0,
        course_id=course.id if course.id else 0,
        block_uuid=block_uuid,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )

    # insert block
    db_session.add(block)
    await db_session.commit()
    await db_session.refresh(block)
    index_activity(activity.id)

    block = BlockRead.model_validate(block)

    return block


async def get_image_block(
    request: Request, block_uuid: str, current_user: PublicUser | AnonymousUser, db_session: AsyncSession
):
    statement = select(Block).where(Block.block_uuid == block_uuid)
    block = (await db_session.execute(statement)).scalars().first()

    if not block:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Image block does not exist"
        )

    # SECURITY: resolve the block's owning course and enforce RBAC so that
    # a user who obtains a block UUID from one org cannot read blocks from
    # another org. Public+published courses remain readable anonymously via
    # check_resource_access's PUBLIC_VIEW branch.
    activity = (await db_session.execute(
        select(Activity).where(Activity.id == block.activity_id)
    )).scalars().first()
    if not activity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Image block does not exist"
        )
    course = (await db_session.execute(
        select(Course).where(Course.id == activity.course_id)
    )).scalars().first()
    if not course:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Image block does not exist"
        )
    await check_resource_access(
        request, db_session, current_user, course.course_uuid, AccessAction.READ
    )

    # Belt-and-braces cross-tenant check: the RBAC "no usergroup linked" rule
    # grants access to any authenticated user, which is too permissive for
    # private course media. For non-public courses, additionally require the
    # caller to be a member of the owning org. Public+published content stays
    # anonymously readable through the RBAC branch above.
    if not course.public and isinstance(current_user, PublicUser):
        if not await is_org_member(current_user.id, block.org_id, db_session):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to this resource",
            )

        # Org-wide two-factor policy, applied after the membership gate.
        await enforce_org_mfa(current_user.id, block.org_id, db_session)  # pragma: no cover - guard mirrors tested call sites; enforce_org_mfa covered centrally

    # The block is activity content: the activity's own gate (drafts,
    # paywall, chapter/activity locks) applies, not just course READ.
    await verify_activity_reader_access(request, activity, course, current_user, db_session)
    return BlockRead.model_validate(block)
