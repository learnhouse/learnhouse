// Pages holding blocks an optional edition adds (diagrams, exercises...) load in
// a build without it: the stand-ins keep every stored attribute through JSON
// and HTML round trips, show nothing, and step aside when the real block is
// installed.
import { describe, expect, test } from "bun:test";
import { Window } from "happy-dom";

const domWindow = new Window({ url: "http://localhost/" });
for (const key of ["document", "navigator", "HTMLElement", "Element", "Node", "Text", "DocumentFragment", "MutationObserver", "DOMParser", "getComputedStyle", "localStorage", "sessionStorage"]) {
  if (domWindow[key] !== undefined && globalThis[key] === undefined) globalThis[key] = domWindow[key];
}
globalThis.window ??= domWindow;

const { getSchema, getHTMLFromFragment, Node } = await import("@tiptap/core");
const { default: StarterKit } = await import("@tiptap/starter-kit");
const { DOMParser: PMDOMParser } = await import("@tiptap/pm/model");
const { keptNodes, KEPT_NODES } = await import("../components/Objects/Editor/Extensions/Plus/keptNodes.ts");
const stub = await import("../ee-stub/components/Editor/plusExtensions.ts");
const stubSlash = await import("../ee-stub/components/Editor/plusSlashItems.ts");

const DIAGRAM = { title: "Loop", data: { layout: "cycle", nodes: [{ id: "a", label: "Seed", x: 10, y: 20 }, { id: "b", label: "Tree" }], links: [{ from: "a", to: "b", label: "grows" }] } };
const SCENE = { title: "Wheel", data: { parts: [{ id: "w", shape: "cylinder", label: "Tyre", radius: 1, length: 0.3, motion: { kind: "spin", axis: "y" } }] } };
const SORT = { blockId: "b1", title: "Sort", instructions: "Group them", categories: [{ id: "c1", label: "A", color: "green" }], items: [{ id: "i1", text: "One", categoryId: "c1" }], shuffle: false };
const RESOURCE = { resourceUuid: "resource_1", resourceType: "file", snapshot: { name: "Syllabus" }, display: "card" };
const PAGE = {
  type: "doc",
  content: [
    { type: "paragraph", content: [{ type: "text", text: "Intro" }] },
    { type: "diagram", attrs: DIAGRAM },
    { type: "scene3d", attrs: SCENE },
    { type: "expSort", attrs: SORT },
    { type: "blockLibrary", attrs: RESOURCE },
    { type: "paragraph", content: [{ type: "text", text: "Outro" }] },
  ],
};

const schema = getSchema([StarterKit, ...stub.eePlusExtensions({ mode: "editor" }), ...keptNodes(stub.eePlusExtensions({ mode: "editor" }))]);

describe("without the edition", () => {
  test("the stub adds no blocks and no menu items", () => {
    expect(stub.eePlusExtensions({ mode: "learner" })).toEqual([]);
    expect(stubSlash.eePlusSlashItems).toEqual([]);
    expect(Object.keys(KEPT_NODES)).toEqual(expect.arrayContaining(["diagram", "scene3d", "blockLibrary", "expSort", "expWordGuess"]));
  });

  test("a page holding the blocks loads and keeps them as stored", () => {
    expect(schema.nodeFromJSON(PAGE).toJSON()).toEqual(PAGE);
  });

  test("they survive the HTML round trip and show no text", () => {
    const el = document.createElement("div");
    el.innerHTML = getHTMLFromFragment(schema.nodeFromJSON(PAGE).content, schema);
    expect(el.textContent).toBe("IntroOutro");
    expect([...el.querySelectorAll("[data-lh-kept]")].every((n) => n.hasAttribute("hidden"))).toBe(true);
    const back = PMDOMParser.fromSchema(schema).parse(el).toJSON();
    expect(back).toEqual(PAGE);
  });

  test("unset attributes stay unset", () => {
    const bare = { type: "doc", content: [{ type: "diagram", attrs: { title: null, data: null } }] };
    expect(schema.nodeFromJSON(bare).toJSON()).toEqual(bare);
  });
});

describe("with the edition", () => {
  test("no stand-in for a block that is installed", () => {
    const real = Node.create({ name: "diagram", group: "block", atom: true });
    const kept = keptNodes([real]).map((e) => e.name);
    expect(kept).not.toContain("diagram");
    expect(kept).toHaveLength(Object.keys(KEPT_NODES).length - 1);
  });
});
