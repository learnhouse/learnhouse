import { deleteActivity } from '@services/courses/activities'
import { deleteAssignmentUsingActivityUUID } from '@services/courses/assignments'

type DeletableActivity = { activity_uuid: string; activity_type?: string }

/** Delete an activity, along with its assignment when it has one. Rejects if either step fails. */
export async function deleteActivityAndAssignment(activity: DeletableActivity, access_token: string): Promise<void> {
  if (activity.activity_type === 'TYPE_ASSIGNMENT') {
    const res = await deleteAssignmentUsingActivityUUID(activity.activity_uuid, access_token)
    // 404: an earlier attempt got this far, so carry on with the activity.
    if (!res.success && res.status !== 404) {
      throw Object.assign(new Error(res.HTTPmessage), { status: res.status, detail: res.data?.detail })
    }
  }
  await deleteActivity(activity.activity_uuid, access_token)
}

/**
 * Delete activities one by one. A failure doesn't stop the others; the caller
 * learns which ones are gone and which ones still exist.
 */
export async function deleteActivities(
  activities: DeletableActivity[],
  access_token: string
): Promise<{ deleted: string[]; failed: string[] }> {
  const deleted: string[] = []
  const failed: string[] = []
  for (const activity of activities) {
    try {
      await deleteActivityAndAssignment(activity, access_token)
      deleted.push(activity.activity_uuid)
    } catch {
      failed.push(activity.activity_uuid)
    }
  }
  return { deleted, failed }
}
