// The actions box on the course page, mounted. Leaving a course deletes the
// learner's progress in it and took one click; Start and Continue could open a
// locked lesson; owners of a sold course had no docked button on phones; and
// nothing after the outline led into the course.

import { afterEach, beforeEach, describe, expect, mock, test } from "bun:test";
import { readFileSync } from "node:fs";
import { Window } from "happy-dom";

const win = new Window({ url: "http://localhost/" });
Object.assign(globalThis, {
  window: win,
  document: win.document,
  HTMLElement: win.HTMLElement,
  IntersectionObserver: class {
    observe() {}
    disconnect() {}
  },
  IS_REACT_ACT_ENVIRONMENT: true,
});
const { createElement, act } = await import("react");
const { createRoot } = await import("react-dom/client");

let member, offers, paywall, sessionUser;
const push = mock();
const startCourse = mock(async () => ({}));
const removeCourse = mock(async () => ({}));
const queryClient = { invalidateQueries: mock(), prefetchQuery() {} };
const none = () => null;

mock.module("react-i18next", () => ({ useTranslation: () => ({ t: (key) => key }) }));
mock.module("react-hot-toast", () => ({ default: { loading: () => "toast", success() {}, error() {} } }));
mock.module("next/navigation", () => ({ useRouter: () => ({ push }) }));
mock.module("@tanstack/react-query", () => ({
  useQueryClient: () => queryClient,
  useQuery: ({ queryKey }) => ({ data: queryKey[0] === "offers" ? offers : paywall, isLoading: false }),
}));
mock.module("@services/courses/activity", () => ({ startCourse, removeCourse }));
mock.module("@services/courses/courses", () => ({ applyForContributor: mock() }));
mock.module("@services/utils/ts/requests", () => ({ revalidateTags: mock(), asArray: (v) => v ?? [] }));
mock.module("@services/config/config", () => ({ getUriWithOrg: (_org, path) => path }));
mock.module("@services/analytics", () => ({ useLHAnalytics: () => ({ track() {} }), AnalyticsEvent: {} }));
mock.module("@ee/services/payments/offers", () => ({ getOffersByResource: mock() }));
mock.module("@ee/services/payments/access", () => ({ getResourcePaywall: mock() }));
mock.module("@ee/components/Payments/OfferCard", () => ({ OfferCard: () => "offer" }));
mock.module("@ee/components/Companies/CourseTeamOffer", () => ({ default: none, useTeamSeatOffers: () => [] }));
mock.module("@components/Contexts/LHSessionContext", () => ({ useLHSession: () => ({ data: sessionUser }) }));
mock.module("@components/Contexts/OrgContext", () => ({
  useOrg: () => ({ id: 1 }),
  useOrgMembership: () => ({ isUserPartOfTheOrg: member }),
}));
mock.module("@components/Hooks/useCourseCertification", () => ({ useCourseCertification: () => ({ isEnabled: false }) }));
mock.module("@components/Objects/Shortcuts/Kbd", () => ({ Keys: none }));
mock.module("@/lib/shortcuts/ShortcutsContext", () => ({ useShortcut() {} }));
mock.module("@/lib/navigation/prefetchRoute", () => ({ prefetchRouteFull() {} }));
mock.module("@/hooks/queries/useActivity", () => ({ activityQueryOptions: () => ({}) }));
mock.module("@/hooks/useContentLanguage", () => ({ useContentLanguage: () => ({ ready: true }) }));
mock.module("../hooks/useContributorStatus", () => ({ useContributorStatus: () => ({ contributorStatus: "NONE" }) }));
mock.module("../components/Objects/Courses/CourseProgress/CourseProgress", () => ({ default: none }));
// DashKit's dialog without Radix: only what the box needs from it.
mock.module("@components/Dashboard/Shared/DashKit/DashKit", () => ({
  buttonClass: () => "",
  Chip: ({ children }) => createElement("span", null, children),
  Button: ({ children, onClick, className }) => createElement("button", { onClick, className }, children),
  ConfirmDialog: ({ open, message, onConfirm }) =>
    open ? createElement("div", { role: "dialog" }, message, createElement("button", { onClick: onConfirm }, "confirm")) : null,
}));
const { default: CoursesActions } = await import("../components/Objects/Courses/CourseActions/CoursesActions.tsx");

const lesson = (id, extra = {}) => ({ id, activity_uuid: `activity_a${id}`, name: `Lesson ${id}`, ...extra });
const CHAPTERS = [{ activities: [] }, { activities: [lesson(1, { is_locked: true }), lesson(2), lesson(3)] }];
const started = (...ids) => ({
  runs: [{ course: { course_uuid: "course_abc" }, steps: ids.map((activity_id) => ({ activity_id, complete: true })) }],
});

let root, box, slot;
async function mount({ trail, chapters = CHAPTERS } = {}) {
  box = document.createElement("div");
  slot = document.createElement("div");
  document.body.append(box, slot);
  root = createRoot(box);
  await act(async () =>
    root.render(
      createElement(CoursesActions, {
        courseuuid: "abc",
        orgslug: "acme",
        course: { course_uuid: "course_abc", chapters },
        trailData: trail,
        outlineSlot: slot,
      }),
    ),
  );
}
const buttons = (el, text) => [...el.querySelectorAll("button")].filter((b) => b.textContent.includes(text));
const click = (button) => act(async () => button.click());
const docked = () => box.querySelector(".fixed button");

const START = "courses.start_course";
const CONTINUE = "shortcuts.continue_course";
const LEAVE = "courses.leave_course";

beforeEach(() => {
  member = true;
  offers = [];
  paywall = undefined;
  sessionUser = { user: { id: 1 }, tokens: { access_token: "t" } };
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.replaceChildren();
  for (const fn of [push, startCourse, removeCourse, queryClient.invalidateQueries]) fn.mockClear();
});

describe("leaving a course", () => {
  test("asks first, and only leaves on confirm", async () => {
    await mount({ trail: started(2) });
    await click(buttons(box, LEAVE)[0]);
    expect(removeCourse).not.toHaveBeenCalled();
    const dialog = box.querySelector('[role="dialog"]');
    expect(dialog.textContent).toContain("courses.leave_course_confirm");
    await click(buttons(dialog, "confirm")[0]);
    expect(removeCourse).toHaveBeenCalledTimes(1);
    expect(startCourse).not.toHaveBeenCalled();
  });

  test("the texts exist in English and Arabic", () => {
    for (const lang of ["en", "ar"]) {
      const { courses } = JSON.parse(readFileSync(new URL(`../locales/${lang}.json`, import.meta.url), "utf8"));
      for (const key of ["leave_course_title", "leave_course_confirm"]) expect(courses[key]).toBeTruthy();
    }
  });
});

describe("start and continue", () => {
  test("start is one click and opens the first open lesson", async () => {
    await mount();
    await click(buttons(box, START)[0]);
    expect(startCourse).toHaveBeenCalledTimes(1);
    expect(push).toHaveBeenCalledWith("/course/abc/activity/a2");
  });

  test("continue skips the locked lesson", async () => {
    await mount({ trail: started(2) });
    await click(buttons(box, CONTINUE)[0]);
    expect(push).toHaveBeenCalledWith("/course/abc/activity/a3");
  });

  test("asks for the locks again when finishing a chapter may have opened the next", async () => {
    const chapters = (drip_reason) => [{ activities: [lesson(1)] }, { drip_reason, activities: [lesson(2, { is_locked: true })] }];
    const refreshed = () => queryClient.invalidateQueries.mock.calls.map(([q]) => q.queryKey);
    await mount({ trail: started(1), chapters: chapters("schedule") });
    expect(refreshed()).toEqual([]);
    await act(async () => root.unmount());
    await mount({ trail: started(1), chapters: chapters("previous") });
    expect(refreshed()).toEqual([["course", "abc", "meta"]]);
  });

  test("the owner of a sold course gets the docked button too", async () => {
    offers = [{ offer_id: 1 }];
    paywall = { success: true, data: { locked: false } };
    await mount({ trail: started(2) });
    expect(box.textContent).toContain("courses.you_own_this_course");
    expect(docked().textContent).toContain(CONTINUE);
    await click(docked());
    expect(push).toHaveBeenCalledWith("/course/abc/activity/a3");
  });
});

describe("below the outline", () => {
  test("the same start button, for members and for visitors of a free course", async () => {
    await mount();
    await click(buttons(slot, START)[0]);
    expect(startCourse).toHaveBeenCalledTimes(1);
    expect(push).toHaveBeenCalledWith("/course/abc/activity/a2");
    await act(async () => root.unmount());

    sessionUser = null;
    push.mockClear();
    await mount();
    await click(buttons(slot, START)[0]);
    expect(push).toHaveBeenCalledWith("/signup?next=%2Fcourse%2Fabc");
  });

  test("continue once started, also in a course the learner bought", async () => {
    await mount({ trail: started(2) });
    expect(buttons(slot, CONTINUE)).toHaveLength(1);
    await act(async () => root.unmount());

    offers = [{ offer_id: 1 }];
    paywall = { success: true, data: { locked: false } };
    await mount({ trail: started(2) });
    expect(buttons(slot, CONTINUE)).toHaveLength(1);
  });

  test("hidden on phones, where the docked button is", async () => {
    await mount();
    expect(slot.firstElementChild.className).toContain("hidden md:flex");
    expect(docked().closest(".fixed").className).toContain("md:hidden");
  });

  test("nothing when the box asks to join or to buy, or the course is empty", async () => {
    member = false;
    await mount();
    expect(box.textContent).toContain("courses.join_organization");
    expect(slot.childElementCount).toBe(0);
    await act(async () => root.unmount());

    member = true;
    offers = [{ offer_id: 1 }];
    paywall = { success: true, data: { locked: true } };
    await mount();
    expect(box.textContent).toContain("offer");
    expect(slot.childElementCount).toBe(0);
    await act(async () => root.unmount());

    offers = [];
    await mount({ chapters: [{ activities: [] }] });
    expect(slot.childElementCount).toBe(0);
  });

  test("the course page puts it between the outline and the community section", () => {
    const page = readFileSync(new URL("../app/orgs/[orgslug]/(withmenu)/course/[courseuuid]/course.tsx", import.meta.url), "utf8");
    expect(page).toContain("outlineSlot={outlineSlot}");
    const at = page.indexOf("ref={setOutlineSlot}");
    expect(at).toBeGreaterThan(page.indexOf('id="course-lessons"'));
    expect(at).toBeLessThan(page.indexOf("<CourseCommunitySection course"));
  });
});
