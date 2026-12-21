import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(`../${p}`, import.meta.url), "utf8");

describe("creating a course with AI", () => {
  test("community builds open the AI course creator in place", () => {
    expect(read("ee-stub/components/Courses/courseStart.ts")).toMatch(/COURSE_START_PATH: string \| null = null/);
    const hook = read("components/Objects/Modals/Course/Create/useAICourse.tsx");
    expect(hook).toMatch(/if \(COURSE_START_PATH\) router\.push/);
    expect(hook).toMatch(/else setOpen\(true\)/);
  });

  test("every entry point starts the same way", () => {
    for (const file of ["app/orgs/[orgslug]/dash/courses/_components/CourseCreationModals.tsx", "components/Dashboard/Onboarding/useFirstCourse.tsx"]) {
      expect(read(file)).toMatch(/useAICourse\(/);
    }
  });
});
