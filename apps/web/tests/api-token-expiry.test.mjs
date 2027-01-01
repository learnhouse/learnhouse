// The end date picked for an API token is in the admin's own time; the API
// must receive the exact moment, wherever its servers are.

import { afterEach, expect, test } from "bun:test";

import { tokenRequest } from "../components/Dashboard/Pages/Org/OrgEditAPIAccess/tokenRequest.ts";

const zone = process.env.TZ;
afterEach(() => {
  if (zone === undefined) delete process.env.TZ;
  else process.env.TZ = zone;
});

const form = { name: "  Reports ", description: " ", rights: {}, expiry: "2027-03-01T09:00" };

test.each([
  ["Asia/Tokyo", "2027-03-01T00:00:00.000Z"],
  ["America/Los_Angeles", "2027-03-01T17:00:00.000Z"],
  ["UTC", "2027-03-01T09:00:00.000Z"],
])("sends the moment picked in %s", (tz, moment) => {
  process.env.TZ = tz;
  expect(tokenRequest(form).expires_at).toBe(moment);
});

test("sends no end date when none is picked", () => {
  expect(tokenRequest({ ...form, expiry: "" }).expires_at).toBeNull();
});

test("tidies the name and leaves an empty description out", () => {
  expect(tokenRequest(form)).toMatchObject({ name: "Reports", description: null, rights: {} });
});
