// The AI apps a member can connect: each has its words, and is recognised by
// the name it registers with.
import { expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { AGENTS, agentFromClientName } from "../components/Dashboard/Pages/Org/OrgEditMCP/agentClients.tsx";

for (const lang of ["en", "ar"]) {
  test(`every app has its name in ${lang}`, () => {
    const { mcp } = JSON.parse(readFileSync(new URL(`../locales/${lang}.json`, import.meta.url), "utf8")).dashboard;
    for (const agent of AGENTS) expect(mcp.agents[agent], agent).toBeTruthy();
  });
}

test("a connected app is recognised by the name it registers with", () => {
  expect(agentFromClientName("Claude Code (learnhouse)")).toBe("claude_code");
  expect(agentFromClientName("Claude")).toBe("claude");
  expect(agentFromClientName("ChatGPT")).toBe("chatgpt");
  expect(agentFromClientName("Codex")).toBe("codex");
  expect(agentFromClientName("Visual Studio Code")).toBe("vscode");
  expect(agentFromClientName("Grok Build")).toBe("cursor");
  expect(agentFromClientName("Cursor")).toBe("cursor");
  expect(agentFromClientName("Some other app")).toBe("other");
});
