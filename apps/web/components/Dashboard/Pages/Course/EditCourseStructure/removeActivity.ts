import { deleteActivity } from '@services/courses/activities'
import { deleteAssignmentUsingActivityUUID } from '@services/courses/assignments'

/**
 * Deletes an activity, and the assignment behind it when there is one. True
 * only once the server says it is gone: a lesson hidden after a refused delete
 * would drop out of the course for good at the next reorder.
 */
export async function removeActivity(activity: { activity_uuid: string; activity_type?: string }, token: string): Promise<boolean> {
  if (activity.activity_type === 'TYPE_ASSIGNMENT') {
    const res = await deleteAssignmentUsingActivityUUID(activity.activity_uuid, token)
    // 404: the assignment was already gone, the activity can still go.
    if (!res.success && res.status !== 404) return false
  }
  const res = await deleteActivity(activity.activity_uuid, token)
  return res.success
}
