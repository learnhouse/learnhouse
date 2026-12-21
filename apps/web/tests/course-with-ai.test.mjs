import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(`../${p}`, import.meta.url), "utf8");

// "Create with AI" goes to Atlas. Community builds resolve @ee to ee-stub:
// they have no Atlas and keep the AI course creator.
describe("creating a course with AI", () => {
  test("community builds keep the AI course creator", () => {
    expect(read("ee-stub/components/Atlas/courseStart.ts")).toMatch(/COURSES_START_IN_ATLAS = false/);
    const hook = read("components/Objects/Modals/Course/Create/useAICourse.tsx");
    expect(hook).toMatch(/if \(COURSES_START_IN_ATLAS\) router\.push/);
    expect(hook).toMatch(/else setOpen\(true\)/);
  });

  test("every entry point starts the same way", () => {
    for (const file of ["app/orgs/[orgslug]/dash/courses/_components/CourseCreationModals.tsx", "components/Dashboard/Onboarding/useFirstCourse.tsx"]) {
      expect(read(file)).toMatch(/useAICourse\(/);
    }
  });
});
