// Text marks from the selection menu: schema, HTML render (what learners get),
// HTML round-trip, token safety, and the selection-menu helpers.
import { describe, expect, test } from "bun:test";
import { Window } from "happy-dom";

const domWindow = new Window({ url: "http://localhost/" });
for (const key of ["document", "navigator", "HTMLElement", "Element", "Node", "Text", "DocumentFragment", "MutationObserver", "Range", "DOMParser"]) {
  if (!(key in globalThis)) globalThis[key] = domWindow[key];
}
globalThis.window ??= domWindow;

const { getSchema } = await import("@tiptap/core");
const { default: StarterKit } = await import("@tiptap/starter-kit");
const { generateHTML, generateJSON } = await import("@tiptap/html");
const M = await import("../components/Objects/Editor/Blocks/marks/textMarks.ts");
const T = await import("../components/Objects/Editor/Blocks/bubble/selectionTools.ts");

const extensions = [StarterKit, ...M.TEXT_MARKS];
const schema = getSchema(extensions);
const doc = (...content) => ({ type: "doc", content: [{ type: "paragraph", content }] });
const txt = (text, ...marks) => (marks.length ? { type: "text", text, marks } : { type: "text", text });

describe("text marks", () => {
  test("all marks are in the schema with their attrs", () => {
    for (const name of ["superscript", "subscript", "textColor", "highlight", "textEffect", "kbd", "spoiler", "definition"]) {
      expect(schema.marks[name]).toBeDefined();
    }
    expect(M.TEXT_MARK_NAMES).toHaveLength(8);
  });

  test("render to learner-safe HTML with tokens only", () => {
    const html = generateHTML(
      doc(
        txt("A", { type: "textColor", attrs: { color: "purple" } }),
        txt("B", { type: "highlight", attrs: { color: "green", style: "marker" } }),
        txt("C", { type: "textEffect", attrs: { effect: "gradient-ocean" } }),
        txt("D", { type: "kbd" }),
        txt("E", { type: "spoiler" }),
        txt("F", { type: "definition", attrs: { note: "A note" } }),
        txt("2", { type: "superscript" }),
        txt("o", { type: "subscript" }),
      ),
      extensions,
    );
    expect(html).toContain('<span data-text-color="purple" class="lh-text-purple">A</span>');
    expect(html).toContain('<mark data-highlight="green" data-highlight-style="marker" class="lh-hl lh-hl-marker lh-hl-green">B</mark>');
    expect(html).toContain('class="lh-fx lh-fx-gradient-ocean"');
    expect(html).toContain('<kbd class="lh-kbd">D</kbd>');
    expect(html).toMatch(/<span data-spoiler="" class="lh-spoiler" tabindex="0" role="button" aria-pressed="false">E<\/span>/);
    expect(html).toContain('data-note="A note"');
    expect(html).toContain("<sup>2</sup>");
    expect(html).toContain("<sub>o</sub>");
  });

  test("unknown tokens never reach class names or styles", () => {
    const html = generateHTML(
      doc(
        txt("x", { type: "textColor", attrs: { color: "red;background:url(x)" } }),
        txt("y", { type: "textEffect", attrs: { effect: "<script>" } }),
        txt("z", { type: "highlight", attrs: { color: "nope", style: "evil" } }),
      ),
      extensions,
    );
    expect(html).not.toContain("url(");
    expect(html).not.toContain("<script>");
    expect(html).toContain('class="lh-hl lh-hl-fill lh-hl-amber"');
  });

  test("definition notes are capped and escaped", () => {
    const html = generateHTML(doc(txt("t", { type: "definition", attrs: { note: '"><img src=x onerror=1>' + "a".repeat(600) } })), extensions);
    // Attribute values are escaped by the DOM serializer: no element is created.
    const host = document.createElement("div");
    host.innerHTML = html;
    expect(host.querySelector("img")).toBeNull();
    expect(host.querySelector("[data-note]").getAttribute("data-note").length).toBeLessThanOrEqual(500);
  });

  test("HTML round-trip keeps every mark and attr (copy/paste between editors)", () => {
    const json = doc(
      txt("A", { type: "textColor", attrs: { color: "teal" } }),
      txt("B", { type: "highlight", attrs: { color: "pink", style: "underline" } }),
      txt("C", { type: "textEffect", attrs: { effect: "wavy" } }),
      txt("D", { type: "kbd" }),
      txt("E", { type: "spoiler" }),
      txt("F", { type: "definition", attrs: { note: "Gloss" } }),
      txt("G", { type: "superscript" }),
    );
    const back = generateJSON(generateHTML(json, extensions), extensions);
    expect(back).toEqual(json);
  });

  test("a document without the new marks is unchanged by the extended schema", () => {
    const plain = doc(txt("Hello "), txt("world", { type: "bold" }));
    expect(schema.nodeFromJSON(plain).toJSON()).toEqual(plain);
  });

  test("superscript and subscript exclude each other", () => {
    expect(schema.marks.superscript.excludes(schema.marks.subscript)).toBe(true);
  });
});

describe("selection menu helpers", () => {
  test("word diff marks additions and deletions", () => {
    const d = T.wordDiff("the quick brown fox", "the slow brown fox jumps");
    expect(d.map((p) => p.kind)).toEqual(["same", "del", "add", "same", "add"]);
    expect(d.filter((p) => p.kind !== "del").map((p) => p.text).join("")).toBe("the slow brown fox jumps");
    expect(d.filter((p) => p.kind !== "add").map((p) => p.text).join("").trim()).toBe("the quick brown fox");
    expect(T.wordDiff("", "new")).toEqual([{ kind: "add", text: "new" }]);
  });

  test("word counts (incl. CJK)", () => {
    expect(T.countWords("Hello  big world")).toEqual({ words: 3, chars: 16 });
    expect(T.countWords("")).toEqual({ words: 0, chars: 0 });
    expect(T.countWords("日本語").words).toBe(3);
  });

  test("passage links use URL text fragments", () => {
    expect(T.passageLink("https://x.test/course/a/activity/b#top", "light energy")).toBe("https://x.test/course/a/activity/b#:~:text=light%20energy");
    const long = T.passageLink("https://x.test/p", "one two three four five six seven eight nine ten");
    expect(long).toBe("https://x.test/p#:~:text=one%20two%20three%20four,seven%20eight%20nine%20ten");
    expect(T.passageLink("https://x.test/p", "co-op")).toContain("co%2Dop");
  });
});
