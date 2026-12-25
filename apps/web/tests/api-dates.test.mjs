import { afterEach, describe, expect, test } from "bun:test";

import { formatRelative as dashFormatRelative } from "../components/Dashboard/Shared/DashKit/DashKit.tsx";
import { formatEpisodeDate } from "../components/Objects/Podcasts/podcastUi.tsx";
import { getCourseEndProgress } from "../components/Pages/Activity/courseEndProgress.ts";
import { parseTrailDate } from "../components/Pages/Trail/trailStats.ts";
import * as format from "../lib/format.ts";

// What the API stores for `Date.now() - msAgo`: UTC, with nothing saying so.
const stored = (msAgo = 0) => new Date(Date.now() - msAgo).toISOString().replace("T", " ").replace("Z", "456");
const HOUR = 3_600_000;

const originalTZ = process.env.TZ;
afterEach(() => {
  if (originalTZ === undefined) delete process.env.TZ;
  else process.env.TZ = originalTZ;
});

for (const zone of ["UTC", "America/Los_Angeles", "Asia/Tokyo"]) {
  describe(`API dates seen from ${zone}`, () => {
    const inZone = (name, fn) =>
      test(name, () => {
        process.env.TZ = zone;
        fn();
      });
    const iso = (value) => format.parseApiDate(value).toISOString();

    inZone("a date-time without a zone is UTC", () => {
      expect(iso("2026-12-24 10:00:00.123456")).toBe("2026-12-24T10:00:00.123Z");
      expect(iso("2026-12-24T10:00:00.123456")).toBe("2026-12-24T10:00:00.123Z");
      expect(iso("2026-12-24 10:00:00")).toBe("2026-12-24T10:00:00.000Z");
      expect(iso("2026-12-24T10:00")).toBe("2026-12-24T10:00:00.000Z");
    });

    inZone("a zone in the value wins", () => {
      expect(iso("2026-12-24T10:00:00Z")).toBe("2026-12-24T10:00:00.000Z");
      expect(iso("2026-12-24T10:00:00.123456+00:00")).toBe("2026-12-24T10:00:00.123Z");
      expect(iso("2026-12-24 10:00:00+01:00")).toBe("2026-12-24T09:00:00.000Z");
      expect(iso("2026-12-24T10:00:00-05:00")).toBe("2026-12-24T15:00:00.000Z");
    });

    inZone("everything else parses as it always did", () => {
      expect(iso("2026-12-24")).toBe(new Date("2026-12-24").toISOString());
      expect(iso(1_798_106_400_000)).toBe(new Date(1_798_106_400_000).toISOString());
      const date = new Date(2026, 11, 24, 10);
      expect(iso(date)).toBe(date.toISOString());
      expect(Number.isNaN(format.parseApiDate("not a date").getTime())).toBe(true);
    });

    inZone("relative times count from the real moment", () => {
      expect(format.formatRelative(stored(), "en")).toBe("a few seconds ago");
      expect(format.formatRelative(stored(3 * HOUR), "en")).toBe("3 hours ago");
      expect(dashFormatRelative(stored(), "en")).toBe("now");
      expect(dashFormatRelative(stored(3 * HOUR), "en")).toBe("3 hours ago");
      expect(dashFormatRelative(stored(3 * HOUR).replace(" ", "T") + "Z", "en")).toBe("3 hours ago");
      expect(dashFormatRelative("", "en")).toBeNull();
      expect(dashFormatRelative("not a date", "en")).toBeNull();
      expect(formatEpisodeDate(stored(10 * HOUR), "en")).toBe("today");
    });

    inZone("absolute dates show the visitor's local day and time", () => {
      const local = {
        UTC: "12/24/26, 8:30 PM",
        "America/Los_Angeles": "12/24/26, 12:30 PM",
        "Asia/Tokyo": "12/25/26, 5:30 AM",
      }[zone];
      const shown = format.formatDateTime("2026-12-24 20:30:00.123456", "en", { dateStyle: "short" });
      expect(shown.replace(/\s+/g, " ")).toBe(local);
      expect(format.formatDate("2026-12-24 20:30:00", "en", { dateStyle: "short" })).toBe(local.split(",")[0]);
    });

    inZone("learner progress dates", () => {
      expect(parseTrailDate("2026-12-24 20:30:00.5")?.toISOString()).toBe("2026-12-24T20:30:00.500Z");
      expect(parseTrailDate("")).toBeNull();
      const course = { course_uuid: "course_a", chapters: [{ id: 1, activities: [{ id: 1, activity_uuid: "activity_a" }] }] };
      const trail = { runs: [{ course: { course_uuid: "course_a" }, steps: [{ activity_id: 1, complete: true, update_date: "2026-12-24 20:30:00" }] }] };
      expect(getCourseEndProgress(course, trail).completedAt?.toISOString()).toBe("2026-12-24T20:30:00.000Z");
    });
  });
}
