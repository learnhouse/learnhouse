// The editor inside a panel: Save and the conflict choice are in its bar, and
// edits are saved (or asked about) before the panel takes the editor away.
import { afterEach, describe, expect, mock, test } from "bun:test";
import { Window } from "happy-dom";

const win = new Window({ url: "http://localhost/" });
globalThis.window = win;
for (const key of ["document", "navigator", "HTMLElement", "Element", "Node", "Text", "DocumentFragment", "MutationObserver"]) globalThis[key] = win[key];
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const React = (await import("react")).default;
const { act } = await import("react");
const { createRoot } = await import("react-dom/client");

const realI18n = await import("react-i18next");
mock.module("react-i18next", () => ({ ...realI18n, useTranslation: () => ({ t: (key, d) => (typeof d === "string" ? d : key), i18n: { language: "en" } }) }));
mock.module("next/dynamic", () => ({ default: () => () => null }));
mock.module("@components/Objects/StyledElements/Tooltip/Tooltip", () => ({ default: ({ children }) => children }));

const { useLeaveEditor } = await import("../components/Objects/Editor/Autosave/useLeaveEditor.ts");
const { useAutosave } = await import("../components/Objects/Editor/Autosave/useAutosave.ts");
const { default: EmbeddedBar } = await import("../components/Objects/Editor/EmbeddedBar.tsx");
const { default: ConflictPrompt } = await import("../components/Objects/Editor/Header/ConflictPrompt.tsx");

function fakeEditor() {
  const listeners = {};
  return {
    text: "",
    on: (name, fn) => (listeners[name] ??= new Set()).add(fn),
    off: (name, fn) => listeners[name]?.delete(fn),
    type(text) {
      this.text = text;
      listeners.update?.forEach((fn) => fn());
    },
  };
}

let root;
let host;
const render = async (el) => {
  if (!root) {
    host = document.createElement("div");
    document.body.appendChild(host);
    root = createRoot(host);
  }
  await act(async () => root.render(el));
};
const close = async () => {
  await act(async () => root?.unmount());
  root = undefined;
};
afterEach(async () => {
  await close();
  document.body.innerHTML = "";
});
const click = (id) => act(async () => host.querySelector(id).click());

describe("leaving an embedded editor", () => {
  const setup = async ({ works = true, confirm = false } = {}) => {
    const s = { editor: fakeEditor(), stored: "", works, confirm, asked: 0, lost: 0, saves: 0, leave: null };
    const Page = () => {
      useLeaveEditor({
        editor: s.editor,
        enabled: true,
        saveOnUnmount: true,
        hasChanges: () => s.editor.text !== s.stored,
        save: async () => {
          s.saves += 1;
          if (s.works) s.stored = s.editor.text;
          return s.works;
        },
        confirmLeave: () => {
          s.asked += 1;
          return s.confirm;
        },
        onLost: () => (s.lost += 1),
        onHandle: React.useCallback((fn) => (s.leave = fn), []),
      });
      return null;
    };
    await render(React.createElement(Page));
    return s;
  };

  test("saves first, and only when there is something to save", async () => {
    const s = await setup();
    expect(await s.leave()).toBe(true);
    expect(s.saves).toBe(0);
    s.editor.type("hello");
    expect(await s.leave()).toBe(true);
    expect([s.stored, s.saves, s.asked]).toEqual(["hello", 1, 0]);
  });

  test("asks when it can't save, and stays without a yes", async () => {
    const s = await setup({ works: false });
    s.editor.type("hello");
    expect(await s.leave()).toBe(false);
    expect(s.asked).toBe(1);
    expect(await s.leave({ ask: false })).toBe(false);
    expect(s.asked).toBe(1);
  });

  test("an editor removed without asking saves on the way out", async () => {
    const s = await setup();
    s.editor.type("hello");
    await close();
    expect([s.stored, s.leave]).toEqual(["hello", null]);
  });

  test("a save that fails on the way out is said, a chosen loss is not", async () => {
    const s = await setup({ works: false, confirm: true });
    s.editor.type("hello");
    expect(await s.leave()).toBe(true);
    await close();
    expect(s.lost).toBe(0);

    const again = await setup({ works: false, confirm: true });
    again.editor.type("one");
    await again.leave();
    again.editor.type("two");
    await close();
    expect(again.lost).toBe(1);
  });
});

describe("autosave", () => {
  test("settling waits for the save, and says when it met a conflict", async () => {
    const editor = fakeEditor();
    let outcome = "saved";
    let saves = 0;
    let autosave;
    const Page = () => {
      autosave = useAutosave({
        editor,
        enabled: true,
        save: async () => {
          saves += 1;
          await new Promise((r) => setTimeout(r, 5));
          return outcome;
        },
      });
      return null;
    };
    await render(React.createElement(Page));
    await act(async () => expect(await autosave.settle()).toBe(true));
    expect(saves).toBe(0);
    await act(async () => editor.type("hello"));
    await act(async () => expect(await autosave.settle()).toBe(true));
    expect([saves, autosave.isClean()]).toEqual([1, true]);
    outcome = "conflict";
    await act(async () => editor.type("more"));
    await act(async () => expect(await autosave.settle()).toBe(false));
    expect(autosave.status).toBe("conflict");
  });
});

describe("the embedded bar", () => {
  test("unsaved edits have a Save button", async () => {
    let saves = 0;
    const save = { status: "unsaved", lastSavedAt: null };
    await render(React.createElement(EmbeddedBar, { editor: null, save, manualSave: { dirty: true, onSave: () => (saves += 1) } }));
    await click('[data-testid="manual-save"]');
    expect(saves).toBe(1);
    await render(React.createElement(EmbeddedBar, { editor: null, save: { status: "saved", lastSavedAt: null } }));
    expect(host.querySelector('[data-testid="manual-save"]')).toBeNull();
  });

  test("a conflict offers both versions", async () => {
    const picked = [];
    const conflict = React.createElement(ConflictPrompt, { busy: false, onKeepMine: () => picked.push("mine"), onTakeTheirs: () => picked.push("theirs") });
    await render(React.createElement(EmbeddedBar, { editor: null, save: { status: "failed", lastSavedAt: null }, conflict }));
    const buttons = [...host.querySelectorAll('[data-testid="editor-conflict"] button')];
    expect(buttons.map((b) => b.textContent)).toEqual(["editor.versioning.conflict.overwrite_mine", "editor.versioning.conflict.discard_mine"]);
    for (const b of buttons) await act(async () => b.click());
    expect(picked).toEqual(["mine", "theirs"]);
  });
});
