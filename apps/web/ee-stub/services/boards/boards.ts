// OSS stub: boards require Enterprise Edition. The OSS dashboard only asks
// for the list (overview counts, route prefetch); there are none.
export async function getBoards(
  _orgId: number,
  _accessToken?: string,
  _options?: { assignedOnly?: boolean }
): Promise<any[]> {
  return []
}
