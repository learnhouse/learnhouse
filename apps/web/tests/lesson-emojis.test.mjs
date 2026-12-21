import { beforeEach, describe, expect, mock, test } from "bun:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

// Lessons carry an emoji like chapters do (extra_metadata.emoji): read by one
// helper, staged by the course editor, shown in every list of lessons.

const updates = [];
const i18n = await import("react-i18next");
mock.module("react-i18next", () => ({ ...i18n, useTranslation: () => ({ t: (k) => k, i18n: {} }) }));
const query = await import("@tanstack/react-query");
mock.module("@tanstack/react-query", () => ({ ...query, useQueryClient: () => ({ invalidateQueries: async () => {} }) }));
mock.module("@components/Contexts/LHSessionContext", () => ({ useLHSession: () => ({ data: { tokens: { access_token: "t" } } }) }));
mock.module("@components/Contexts/CourseContext", () => ({ useCourse: () => ({ courseStructure: { course_uuid: "course_a" } }) }));
mock.module("@services/courses/chapters", () => ({ updateChapter: async (...a) => updates.push(["chapter", ...a]) }));
mock.module("@services/courses/activities", () => ({
  updateActivity: async (...a) => {
    updates.push(["activity", ...a]);
    return { success: a[1] !== "activity_bad" };
  },
}));
let draft;
let section;
mock.module("../components/Dashboard/Pages/Course/courseEditorSave", () => ({
  useSectionDraft: (_id, meta) => {
    section = meta;
    return { value: draft, set: (v) => (draft = v), clear: () => (draft = undefined) };
  },
}));

const { ChapterEmoji, ItemEmoji, getChapterEmoji, getItemEmoji } = await import(
  "../components/Objects/Courses/ChapterEmoji/ChapterEmoji.tsx"
);
const { useRenameDraft } = await import("../components/Dashboard/Pages/Course/EditCourseStructure/useRenameDraft.ts");
const { CourseOutlineList } = await import("../components/Pages/Courses/CourseOutlineList.tsx");
const { ItemEmojiButton } = await import(
  "../components/Dashboard/Pages/Course/EditCourseStructure/DraggableElements/ChapterEmojiButton.tsx"
);
const { NavStepButton } = await import("../components/Pages/Activity/ActivityNavBar.tsx");

const h = React.createElement;
const html = (el) => renderToStaticMarkup(el);
const withEmoji = (emoji, rest = {}) => ({ ...rest, extra_metadata: { emoji } });

describe("reading the emoji", () => {
  test("one rule for chapters and lessons", () => {
    expect(getChapterEmoji).toBe(getItemEmoji);
    expect(getItemEmoji(withEmoji(" 🐋 "))).toBe("🐋");
    for (const bad of [undefined, null, {}, withEmoji(3), withEmoji(" "), withEmoji("x".repeat(17))]) {
      expect(getItemEmoji(bad)).toBe("");
    }
  });

  test("shown before the name, or in place of an icon", () => {
    expect(html(h(ItemEmoji, { item: withEmoji("🐋") }))).toContain('aria-hidden="true"');
    expect(html(h(ItemEmoji, { item: withEmoji("🐋"), fallback: h("svg") }))).not.toContain("<svg");
    expect(html(h(ItemEmoji, { item: {}, fallback: h("svg") }))).toBe("<svg></svg>");
    expect(html(h(ItemEmoji, { item: {} }))).toBe("");
    expect(html(h(ChapterEmoji, { chapter: withEmoji("🗺️") }))).toContain("me-[0.35em]");
  });
});

describe("where lessons are listed", () => {
  test("course outline", () => {
    const lesson = (name, emoji) => ({
      activity: { ...withEmoji(emoji), id: name, activity_uuid: `activity_${name}`, name, activity_type: "TYPE_DYNAMIC" },
      done: false, current: false, locked: false, href: "#",
    });
    const activities = [lesson("Whales", "🐋"), lesson("Plain")];
    const model = {
      chapters: [{ chapter: { name: "Ocean", chapter_uuid: "chapter_o" }, index: 0, activities, completed: 0, total: 2, current: true, locked: false }],
      focusChapterIndex: 0,
    };
    const out = html(h(CourseOutlineList, { model }));
    expect(out).toMatch(/🐋<\/span>\s*Whales/);
    expect(out.match(/leading-none me-/g)).toHaveLength(1);
  });

  test("previous and next buttons", () => {
    const button = (props) => html(h(NavStepButton, { direction: "next", title: "Whales", emoji: "🐋", onClick() {}, ...props }));
    expect(button()).toContain("🐋");
    // The spoken label stays the plain name.
    expect(button()).toContain('aria-label="common.next: Whales"');
    expect(button({ finish: true })).not.toContain("🐋");
  });

  test("the editor tile rests on the type icon", () => {
    const Icon = () => h("i", { "data-type-icon": true });
    const tile = (emoji) => html(h(ItemEmojiButton, { emoji, onChange() {}, size: "sm", icon: Icon }));
    expect(tile("")).toContain("data-type-icon");
    expect(tile("")).toContain("chapter_emoji.add");
    expect(tile("🐋")).not.toContain("data-type-icon");
    expect(tile("🐋")).toContain("🐋");
  });
});

// A hook with no state of its own here: render it once and hand back its value.
function Probe({ onApi }) {
  onApi(useRenameDraft());
  return null;
}

function useDraft() {
  let api;
  html(h(Probe, { onApi: (value) => (api = value) }));
  return api;
}

describe("staging a lesson emoji", () => {
  beforeEach(() => {
    draft = undefined;
    updates.length = 0;
  });

  test("is an unsaved edit until it matches what is saved", () => {
    useDraft().setActivityEmoji("activity_1", "🐋", "");
    expect(useDraft().activityEmoji("activity_1", "")).toBe("🐋");
    expect(useDraft().isActivityRenamed("activity_1")).toBe(true);
    expect(useDraft().activityEmoji("activity_2", "📖")).toBe("📖");
    useDraft().setActivityEmoji("activity_1", "", "");
    expect(draft).toBeUndefined();
  });

  test("is saved with the new name in one request", async () => {
    useDraft().renameActivity("activity_1", " Whales ", "Old");
    useDraft().setActivityEmoji("activity_1", "🐋", "");
    useDraft().setActivityEmoji("activity_2", "", "📖");
    useDraft().renameActivity("activity_3", "Only a name", "Old");
    await section.save(draft);
    expect(updates).toEqual([
      ["activity", { name: "Whales", extra_metadata: { emoji: "🐋" } }, "activity_1", "t"],
      ["activity", { name: "Only a name" }, "activity_3", "t"],
      ["activity", { extra_metadata: { emoji: null } }, "activity_2", "t"],
    ]);
  });

  test("a refused save is reported", async () => {
    useDraft().setActivityEmoji("activity_bad", "🐋", "");
    await expect(section.save(draft)).rejects.toThrow("rename_failed");
  });
});
