// The embedded editor with live editing off, as mounted by a panel: its edits
// reach the API whichever way it is closed, and a conflict can be settled.
import { afterEach, beforeEach, describe, expect, mock, test } from "bun:test";
import { readFileSync } from "node:fs";
import { Window } from "happy-dom";

const win = new Window({ url: "http://localhost/" });
globalThis.window = win;
for (const key of ["document", "navigator", "HTMLElement", "Element", "Node", "Text", "DocumentFragment", "MutationObserver", "DOMParser", "getComputedStyle", "localStorage", "sessionStorage", "SVGElement", "CustomEvent", "ResizeObserver"]) globalThis[key] = win[key];
globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 0);
globalThis.cancelAnimationFrame = clearTimeout;
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const React = (await import("react")).default;
const { act } = await import("react");
const { createRoot } = await import("react-dom/client");

const toasts = [];
const realI18n = await import("react-i18next");
const t = (key, d) => (typeof d === "string" ? d : key);
mock.module("react-i18next", () => ({ ...realI18n, useTranslation: () => ({ t, i18n: { language: "en" } }) }));
const toast = Object.assign(() => {}, { error: (m) => toasts.push(m), success: () => {}, promise: (p) => p });
mock.module("react-hot-toast", () => ({ default: toast, toast, Toaster: () => null }));

// The document, without the editor's own drawing.
let editor;
const doc = (text) => ({ type: "doc", content: [{ type: "paragraph", content: [{ type: "text", text }] }] });
const realTiptap = await import("@tiptap/react");
mock.module("@tiptap/react", () => ({
  ...realTiptap,
  EditorContent: () => null,
  useEditor: (options) => {
    const [made] = React.useState(() => {
      const listeners = {};
      let json = options.content;
      return {
        isDestroyed: false,
        on: (name, fn) => (listeners[name] ??= new Set()).add(fn),
        off: (name, fn) => listeners[name]?.delete(fn),
        setEditable() {},
        getJSON: () => json,
        commands: { setContent: (next) => (json = next) },
        type(text) {
          json = doc(text);
          this.latest.onUpdate({ editor: this });
          listeners.update?.forEach((fn) => fn());
        },
      };
    });
    made.latest = options;
    editor = made;
    return made;
  },
}));
// Parts loaded on demand stay out, except the bar this is about.
let bar;
mock.module("next/dynamic", () => ({ default: (load) => (/EmbeddedBar/.test(String(load)) ? (p) => React.createElement(bar.default, p) : () => null) }));
bar = await import("../components/Objects/Editor/EmbeddedBar.tsx");
mock.module("@components/Objects/StyledElements/Tooltip/Tooltip", () => ({ default: ({ children }) => children }));
mock.module("@components/Contexts/OrgContext", () => ({ OrgContext: React.createContext(null), OrgProvider: ({ children }) => children, useOrg: () => ({ id: 1, slug: "acme" }), useOrgMembership: () => ({}) }));
mock.module("@components/Contexts/LHSessionContext", () => ({ SessionContext: React.createContext(null), SessionGate: ({ children }) => children, default: ({ children }) => children, useLHSession: () => ({ data: { tokens: { access_token: "tok" } } }) }));
mock.module("@components/Contexts/AuthContext", () => ({ useAuth: () => ({ getAccessToken: async () => "tok" }) }));
const realCourse = await import("@components/Contexts/CourseContext");
mock.module("@components/Contexts/CourseContext", () => ({ ...realCourse, CourseProvider: ({ children }) => children, useCourse: () => ({}), useCourseDispatch: () => () => {} }));
const realAIEditor = await import("@ee/components/Contexts/AI/AIEditorContext");
mock.module("@ee/components/Contexts/AI/AIEditorContext", () => ({ ...realAIEditor, useAIEditor: () => ({}), useAIEditorDispatch: () => () => {} }));
const realAIFeature = await import("@components/Hooks/useAIFeature");
mock.module("@components/Hooks/useAIFeature", () => ({ ...realAIFeature, default: () => false }));
mock.module("@components/Hooks/usePlan", () => ({ usePlan: () => "pro" }));
mock.module("@services/analytics", () => ({ useLHAnalytics: () => ({ track() {} }), AnalyticsEvent: {} }));
mock.module("../components/Objects/Editor/Collab/useActivityCollab", () => ({ useActivityCollab: () => ({ phase: "disabled" }) }));
mock.module("../components/Objects/Editor/Collab/CollabNotice", () => ({ default: () => null }));
const kit = readFileSync(new URL("../components/Dashboard/Shared/DashKit/DashKit.tsx", import.meta.url), "utf8");
const kitNames = [...kit.matchAll(/^export (?:const|function) (\w+)/gm)].map((m) => m[1]);
mock.module("@components/Dashboard/Shared/DashKit/DashKit", () => ({ buttonClass: () => "", ...Object.fromEntries(kitNames.map((name) => [name, () => null])) }));
mock.module("@components/Objects/Editor/Extensions/Plus", () => ({ plusExtensions: () => [] }));
const realReach = await import("../components/Objects/Editor/Extensions/Dynamic/DynamicReach");
mock.module("../components/Objects/Editor/Extensions/Dynamic/DynamicReach", () => ({ ...realReach, DynamicActivityContext: React.createContext(null), DynamicReachProvider: ({ children }) => children }));

const { default: EditorWrapper } = await import("../components/Objects/Editor/EditorWrapper.tsx");

const ACTIVITY = { activity_uuid: "activity_1", activity_sub_type: "SUBTYPE_DYNAMIC_PAGE", name: "One", current_version: 1, details: {} };
let server;
let root;
let host;
let leave;
beforeEach(async () => {
  toasts.length = 0;
  server = { version: 1, text: "start", based: [], online: true };
  globalThis.fetch = async (url, init = {}) => {
    if (!server.online) throw new TypeError("Failed to fetch");
    const reply = (body, status = 200) => new Response(JSON.stringify(body), { status });
    const method = init.method || "GET";
    if (method === "PUT") {
      const body = JSON.parse(init.body);
      if (String(url).includes("/content/autosave")) {
        server.based.push(body.base_version);
        if (body.base_version !== server.version) return reply({ detail: { current_version: server.version, last_modified_by: "Sam" } }, 409);
      }
      server.version += 1;
      server.text = body.content.content[0].content[0].text;
      return reply({ current_version: server.version, update_date: "" });
    }
    return reply({ current_version: server.version, content: doc(server.text), last_modified_by_username: "Sam" });
  };
  win.confirm = () => false;
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  await act(async () =>
    root.render(
      React.createElement(EditorWrapper, {
        embedded: true,
        activity: ACTIVITY,
        course: { course_uuid: "course_1" },
        org: { slug: "acme" },
        content: doc("start"),
        onLeaveHandle: (fn) => (leave = fn),
      })
    )
  );
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});
const wait = (ms = 10) => act(async () => void (await new Promise((r) => setTimeout(r, ms))));
const type = (text) => act(async () => editor.type(text));
const shown = () => host.querySelector('[data-testid="save-status"]').dataset.status;
const conflict = () => [...host.querySelectorAll('[data-testid="editor-conflict"] button')];

describe("the embedded editor, saving by hand", () => {
  test("its Save button saves", async () => {
    await type("typed");
    expect(shown()).toBe("unsaved");
    await act(async () => host.querySelector('[data-testid="manual-save"]').click());
    await wait();
    expect([server.text, shown()]).toEqual(["typed", "saved"]);
  });

  test("leaving saves, each time on the version before", async () => {
    await type("one");
    await act(async () => expect(await leave()).toBe(true));
    await type("two");
    await act(async () => expect(await leave()).toBe(true));
    expect([server.text, server.based]).toEqual(["two", [1, 2]]);
  });

  test("closing it without a word saves too", async () => {
    await type("typed");
    await act(async () => root.render(null));
    await wait();
    expect(server.text).toBe("typed");
    expect(toasts).toEqual([]);
  });

  test("it stays when nothing can be saved, and says so when it is gone", async () => {
    await type("typed");
    server.online = false;
    await act(async () => expect(await leave()).toBe(false));
    expect(shown()).toBe("unsaved");
    await act(async () => root.render(null));
    await wait();
    expect(toasts).toEqual(["editor.save_error"]);
  });

  test("a link saves before it is followed", async () => {
    await type("typed");
    const a = document.createElement("a");
    a.href = "http://localhost/course/1";
    let followed = 0;
    a.addEventListener("click", (e) => {
      e.preventDefault();
      followed += 1;
      expect(server.text).toBe("typed");
    });
    document.body.appendChild(a);
    await act(async () => a.click());
    await wait();
    expect(followed).toBe(1);
  });

  test("a conflict: mine stays", async () => {
    await type("mine");
    server.version = 5;
    server.text = "theirs";
    await act(async () => host.querySelector('[data-testid="manual-save"]').click());
    await wait();
    expect(server.text).toBe("theirs");
    await act(async () => conflict()[0].click());
    await wait();
    expect([server.text, conflict().length, shown()]).toEqual(["mine", 0, "saved"]);
  });

  test("a conflict: theirs is loaded in place, and can be edited on", async () => {
    await type("mine");
    server.version = 5;
    server.text = "theirs";
    await act(async () => expect(await leave({ ask: false })).toBe(false));
    await act(async () => conflict()[1].click());
    await wait();
    expect([editor.getJSON(), conflict().length, shown()]).toEqual([doc("theirs"), 0, "saved"]);
    await type("theirs and mine");
    await act(async () => expect(await leave()).toBe(true));
    expect(server.text).toBe("theirs and mine");
  });
});
