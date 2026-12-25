// course_completed was never sent: the activity page looked for
// run.course_uuid / step.activity_uuid, which trail payloads don't have.
// Synthetic trail shapes mirror TrailRunRead / TrailStep.

import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { courseProgress, isCourseComplete, willCompleteCourse } from "../lib/courses/completion.ts";

const course = {
  course_uuid: "course_abc",
  chapters: [
    { activities: [{ id: 1 }, { id: 2 }] },
    { activities: [{ id: 3 }] },
  ],
};
const trail = (ids, uuid = "course_abc") => ({
  runs: [
    { course: { course_uuid: "course_other" }, steps: [{ activity_id: 1, complete: true }] },
    { course: { course_uuid: uuid }, steps: ids.map((id) => ({ activity_id: id, complete: true })) },
  ],
});

describe("willCompleteCourse", () => {
  test("true when the activity is the last one open, in any order", () => {
    expect(willCompleteCourse(trail([1, 3]), course, 2)).toBe(true);
    expect(willCompleteCourse(trail([2, 3]), course, 1)).toBe(true);
  });

  test("false while other activities are open", () => {
    expect(willCompleteCourse(trail([1]), course, 2)).toBe(false);
    expect(willCompleteCourse(undefined, course, 2)).toBe(false);
  });

  test("matches runs with or without the course_ prefix", () => {
    expect(willCompleteCourse(trail([1, 3], "abc"), course, 2)).toBe(true);
  });

  test("ignores incomplete steps and activities outside the course", () => {
    const t = { runs: [{ course: { course_uuid: "course_abc" }, steps: [{ activity_id: 1, complete: false }, { activity_id: 3, complete: true }] }] };
    expect(willCompleteCourse(t, course, 2)).toBe(false);
    expect(willCompleteCourse(trail([1, 2, 3]), course, 99)).toBe(false);
  });

  test("a one-activity course completes even with no run yet", () => {
    expect(willCompleteCourse({ runs: [] }, { course_uuid: "c", chapters: [{ activities: [{ id: 7 }] }] }, 7)).toBe(true);
  });
});

describe("isCourseComplete", () => {
  test("needs every activity complete", () => {
    expect(isCourseComplete(trail([1, 2, 3]), course)).toBe(true);
    expect(isCourseComplete(trail([1, 2]), course)).toBe(false);
    expect(isCourseComplete(trail([1, 2, 3]), { course_uuid: "x", chapters: [] })).toBe(false);
    expect(isCourseComplete(null, course)).toBe(false);
  });
});

describe("courseProgress", () => {
  const run = (done, total, uuid = "course_abc") => ({
    runs: [{ course: { course_uuid: uuid }, course_total_steps: total, course_completed_steps: done, steps: [] }],
  });

  test("null until the learner starts the course", () => {
    expect(courseProgress(undefined, "course_abc")).toBe(null);
    expect(courseProgress({ runs: [] }, "course_abc")).toBe(null);
    expect(courseProgress(run(1, 5, "course_other"), "course_abc")).toBe(null);
  });

  test("counts a started course, with or without the course_ prefix", () => {
    expect(courseProgress(run(2, 5), "course_abc")).toEqual({ done: 2, total: 5, percent: 40, completed: false });
    expect(courseProgress(run(2, 5), "abc")?.percent).toBe(40);
    expect(courseProgress(run(0, 5), "course_abc")).toEqual({ done: 0, total: 5, percent: 0, completed: false });
  });

  test("100% only once everything is done", () => {
    expect(courseProgress(run(199, 200), "course_abc")).toMatchObject({ percent: 99, completed: false });
    expect(courseProgress(run(5, 5), "course_abc")).toMatchObject({ percent: 100, completed: true });
  });

  test("a course with nothing published is not completed", () => {
    expect(courseProgress(run(0, 0), "course_abc")).toEqual({ done: 0, total: 0, percent: 0, completed: false });
  });

  test("reads the steps when the API sends no count", () => {
    const t = { runs: [{ course: { course_uuid: "course_abc" }, course_total_steps: 2, steps: [{ activity_id: 1, complete: true }, { activity_id: 2, complete: false }] }] };
    expect(courseProgress(t, "course_abc")).toMatchObject({ done: 1, percent: 50 });
  });
});

describe("call sites", () => {
  test("the activity page and session completion use the shared check", () => {
    const page = readFileSync(new URL("../app/orgs/[orgslug]/(withmenu)/course/[courseuuid]/activity/[activityid]/activity.tsx", import.meta.url), "utf8");
    expect(page).toContain("willCompleteCourse(props.trailData, props.course, props.activity.id)");
    expect(page).not.toMatch(/run\.course_uuid === props\.course\.course_uuid/);
    const session = readFileSync(new URL("../components/Objects/Activities/ActivitySession/SessionCompletion.tsx", import.meta.url), "utf8");
    expect(session).toContain("AnalyticsEvent.CourseCompleted");
    expect(session).not.toContain("will_complete_course: false");
  });
});
