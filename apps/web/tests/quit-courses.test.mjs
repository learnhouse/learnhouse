// "Quit all" on the progress page hid a failure part-way and kept listing the
// courses it had already removed.

import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { quitCourses } from "../lib/courses/quitCourses.ts";

const setup = (failOn) => {
  const calls = [];
  return {
    calls,
    deps: {
      quit: async (uuid) => {
        if (uuid === failOn) throw new Error("nope");
        calls.push(`quit ${uuid}`);
      },
      onProgress: (percent) => calls.push(percent),
      refresh: async () => calls.push("refresh"),
    },
  };
};

describe("quitCourses", () => {
  test("quits each course in turn, then refreshes once", async () => {
    const { calls, deps } = setup();
    await quitCourses(["a", "b", "c"], deps);
    expect(calls).toEqual(["quit a", 33, "quit b", 67, "quit c", 100, "refresh"]);
  });

  test("a failure part-way still refreshes, and reaches the caller", async () => {
    const { calls, deps } = setup("b");
    await expect(quitCourses(["a", "b", "c"], deps)).rejects.toThrow("nope");
    expect(calls).toEqual(["quit a", 33, "refresh"]);
  });
});

describe("call sites", () => {
  test("quit all tells the learner when it stops early", () => {
    const courses = readFileSync(new URL("../components/Pages/Trail/MyCourses.tsx", import.meta.url), "utf8");
    expect(courses).toContain("await quitCourses(");
    expect(courses).toContain("toast.error(t('courses.quit_all_courses_error'))");
  });
});
