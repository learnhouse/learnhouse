// A refused lesson request must fail with its status instead of passing the
// error body on as if it were the lesson, and the lesson page's metadata must
// keep telling "missing" (404) apart from everything else without throwing.
import { beforeEach, describe, expect, mock, test } from "bun:test";

mock.module("server-only", () => ({}));
mock.module("next/navigation", () => ({
  notFound: () => { throw new Error("NEXT_NOT_FOUND"); },
  permanentRedirect: (to) => { throw new Error(`REDIRECT ${to}`); },
}));
mock.module("@/lib/auth/server", () => ({
  getServerSession: async () => null,
  hasSessionCookie: async () => false,
}));
mock.module("@/lib/seo/context.server", () => ({
  getSeoContext: async () => ({
    seo: {}, org: { name: "Academy", org_uuid: "org_1" }, lang: "en", base: "https://school.test",
    url: async (path) => `https://school.test${path}`,
  }),
}));
mock.module("@/lib/seo/resolve.server", () => ({
  resolvePublicKey: async () => ({ bare_uuid: "c1", canonical_key: "c1", restricted: false }),
}));
mock.module("@services/courses/courses", () => ({
  getCourseMetadata: async () => ({ course_uuid: "course_c1", name: "Knots", public: true, published: true }),
}));
mock.module("../app/orgs/[orgslug]/(withmenu)/course/[courseuuid]/activity/[activityid]/activity.tsx", () => ({
  default: () => null,
}));

const { getActivityWithAuthHeader } = await import("../services/courses/activities.ts");
const { generateMetadata } = await import(
  "../app/orgs/[orgslug]/(withmenu)/course/[courseuuid]/activity/[activityid]/page.tsx"
);
const { default: ActivitySeo } = await import(
  "../app/orgs/[orgslug]/@seo/course/[courseuuid]/activity/[activityid]/page.tsx"
);

let reply;
beforeEach(() => {
  globalThis.fetch = async () => reply();
});
const json = (status, body) => () => new Response(JSON.stringify(body), { status });
const props = () => ({
  params: Promise.resolve({ orgslug: "school", courseuuid: "c1", activityid: "a1" }),
  searchParams: Promise.resolve({}),
});

describe("getActivityWithAuthHeader", () => {
  for (const [status, detail] of [[500, "Internal Server Error"], [403, "Access denied"], [404, "Activity not found"]]) {
    test(`a ${status} answer rejects with its status`, async () => {
      reply = json(status, { detail });
      const error = await getActivityWithAuthHeader("a1", null, null).catch((e) => e);
      expect(error).toBeInstanceOf(Error);
      expect(error.status).toBe(status);
      expect(error.message).toBe(detail);
    });
  }

  test("a lesson is returned as is, and a missing id asks nothing", async () => {
    reply = json(200, { activity_uuid: "activity_a1", name: "Bowline" });
    expect((await getActivityWithAuthHeader("a1", null, null)).name).toBe("Bowline");
    reply = () => { throw new Error("no request expected"); };
    expect(await getActivityWithAuthHeader("null", null, null)).toBeNull();
  });
});

describe("server side of the lesson page", () => {
  test("a lesson that doesn't exist is still a 404", async () => {
    reply = json(404, { detail: "Activity not found" });
    await expect(generateMetadata(props())).rejects.toThrow("NEXT_NOT_FOUND");
  });

  for (const status of [401, 403, 500]) {
    test(`a ${status} answer renders the page, unindexed`, async () => {
      reply = json(status, { detail: "Nope" });
      const meta = await generateMetadata(props());
      expect(JSON.stringify(meta.robots)).toContain('"index":false');
      expect(await ActivitySeo(props())).toBeNull();
    });
  }

  test("an unreachable API renders the page, unindexed", async () => {
    reply = () => { throw new TypeError("fetch failed"); };
    const meta = await generateMetadata(props());
    expect(JSON.stringify(meta.robots)).toContain('"index":false');
    expect(await ActivitySeo(props())).toBeNull();
  });
});
