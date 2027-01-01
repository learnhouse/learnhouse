// Saving an episode takes up to three requests: its details, then the audio,
// then the cover. The list must show what was saved even when a later one fails.

import { describe, expect, test } from "bun:test";

import { saveEpisodeChanges } from "../components/Dashboard/Pages/Podcast/EditPodcastEpisodes/episodeSave.ts";

function calls(overrides = {}) {
  const log = [];
  const step = (name) => async () => {
    log.push(name);
    if (overrides[name]) throw new Error(overrides[name]);
  };
  return { log, details: step("details"), files: [step("audio"), step("cover")], refresh: step("refresh") };
}

describe("saveEpisodeChanges", () => {
  test("saves everything, then refreshes the list once", async () => {
    const { log, ...steps } = calls();
    await saveEpisodeChanges(steps);
    expect(log).toEqual(["details", "audio", "cover", "refresh"]);
  });

  test("refreshes the list when a file is refused, and still reports it", async () => {
    const { log, ...steps } = calls({ cover: "File too large" });
    await expect(saveEpisodeChanges(steps)).rejects.toThrow("File too large");
    expect(log).toEqual(["details", "audio", "cover", "refresh"]);
  });

  test("reports the refused file even when the refresh fails too", async () => {
    const { log, ...steps } = calls({ audio: "File too large", refresh: "offline" });
    await expect(saveEpisodeChanges(steps)).rejects.toThrow("File too large");
    expect(log).toEqual(["details", "audio", "refresh"]);
  });

  test("leaves the list alone when nothing was saved", async () => {
    const { log, ...steps } = calls({ details: "Not allowed" });
    await expect(saveEpisodeChanges(steps)).rejects.toThrow("Not allowed");
    expect(log).toEqual(["details"]);
  });
});
