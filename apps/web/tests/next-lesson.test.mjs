// Start, Continue, the prefetch and the progress page's "Next" each picked a
// lesson their own way: Continue could open a locked lesson, and Start did
// nothing when the first chapter was empty. Synthetic shapes mirror
// ChapterRead / TrailRunRead / TrailStep.

import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { getNextLesson } from "../lib/courses/nextLesson.ts";
import { runProgress } from "../lib/courses/completion.ts";

const lesson = (id, extra = {}) => ({ id, activity_uuid: `activity_a${id}`, name: `Lesson ${id}`, ...extra });
const locked = (id) => lesson(id, { is_locked: true });
const course = (...chapters) => ({
  course_uuid: "course_abc",
  chapters: chapters.map((activities, i) => ({ id: i + 1, name: `Chapter ${i + 1}`, activities })),
});
const run = (...ids) => ({ steps: ids.map((activity_id) => ({ activity_id, complete: true })) });
const nextId = (c, r) => getNextLesson(c, r)?.activityId ?? null;

describe("starting (no run yet)", () => {
  test("opens the first lesson", () => {
    const c = course([lesson(1), lesson(2)]);
    for (const r of [undefined, null, false, {}, { steps: [] }, { steps: null }]) expect(nextId(c, r)).toBe("a1");
  });

  test("skips locked lessons, also across chapters", () => {
    expect(nextId(course([locked(1), lesson(2)]))).toBe("a2");
    expect(nextId(course([locked(1), locked(2)], [lesson(3)]))).toBe("a3");
  });

  test("skips an empty first chapter", () => {
    expect(nextId(course([], [lesson(1)]))).toBe("a1");
    expect(nextId({ chapters: [{ id: 1 }, { id: 2, activities: [lesson(1)] }] })).toBe("a1");
  });

  test("skips lessons without a uuid", () => {
    expect(nextId(course([lesson(1, { activity_uuid: null }), lesson(2)]))).toBe("a2");
    expect(nextId(course([lesson(1, { activity_uuid: undefined })]))).toBeNull();
  });
});

describe("continuing", () => {
  test("opens the first unfinished lesson, in course order", () => {
    const c = course([lesson(1), lesson(2)], [lesson(3), lesson(4)]);
    expect(nextId(c, run(1))).toBe("a2");
    expect(nextId(c, run(1, 2, 4))).toBe("a3");
    expect(nextId(c, run(3))).toBe("a1");
  });

  test("skips a locked lesson for the next open one", () => {
    expect(nextId(course([lesson(1), locked(2), lesson(3)]), run(1))).toBe("a3");
  });

  test("a step that is not complete is still to do (assignment sent back or retried)", () => {
    const c = course([lesson(1), lesson(2), lesson(3)]);
    const r = { steps: [{ activity_id: 1, complete: true }, { activity_id: 2, complete: false }] };
    expect(nextId(c, r)).toBe("a2");
  });

  test("everything open is done: back to the first open lesson", () => {
    expect(nextId(course([lesson(1), lesson(2)]), run(1, 2))).toBe("a1");
    expect(nextId(course([locked(1), lesson(2), lesson(3)], [locked(4)]), run(2, 3))).toBe("a2");
  });
});

describe("nothing to open", () => {
  test("only locked lessons: the first one, whose page explains the lock", () => {
    expect(nextId(course([locked(1), locked(2)]))).toBe("a1");
    expect(nextId(course([locked(1), locked(2)]), run(1))).toBe("a1");
  });

  test("no lessons, no course", () => {
    for (const c of [course(), course([]), {}, { chapters: null }, null, undefined]) expect(getNextLesson(c)).toBeNull();
  });
});

describe("what comes back", () => {
  test("the lesson with its chapter", () => {
    const c = course([lesson(1)], [lesson(2)]);
    expect(getNextLesson(c, run(1))).toEqual({
      activity: c.chapters[1].activities[0],
      chapter: c.chapters[1],
      chapterIndex: 1,
      activityId: "a2",
      unfinished: true,
    });
  });

  test("unfinished is false for the fallbacks, so nothing announces them as next", () => {
    expect(getNextLesson(course([lesson(1)]), run(1)).unfinished).toBe(false);
    expect(getNextLesson(course([locked(1)])).unfinished).toBe(false);
    expect(getNextLesson(course([locked(1), lesson(2)]), run(2)).unfinished).toBe(false);
  });
});

describe("call sites", () => {
  const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

  test("the course page and the progress page share the helper", () => {
    const actions = read("../components/Objects/Courses/CourseActions/CoursesActions.tsx");
    expect(actions).toContain("getNextLesson(course, isStarted)");
    expect(actions).not.toContain("doneIds");
    expect(actions).not.toContain("firstChapter");
    const next = read("../components/Pages/Trail/useNextActivity.ts");
    expect(next).toContain("getNextLesson(course, s.run)");
    expect(next).not.toContain("doneIds");
    // Its card reads "Next: <lesson>".
    expect(next).toContain("next?.unfinished ? next : null");
  });

  test("the progress card doesn't count a reopened assignment as done either", () => {
    const card = read("../components/Pages/Trail/TrailCourseCard.tsx");
    expect(card).not.toContain("props.run.steps.length");
    expect(card).toContain("runProgress(props.run)");
    const steps = [{ complete: true }, { complete: false }];
    expect(runProgress({ course_total_steps: 2, steps })).toMatchObject({ done: 1, percent: 50, completed: false });
  });
});
