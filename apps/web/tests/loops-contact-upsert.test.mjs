// Contact sync with Loops: a duplicate email updates the existing contact,
// and a rate-limited call is tried once more. All fixtures are synthetic.

import { beforeEach, describe, expect, mock, test } from "bun:test";

mock.module("server-only", () => ({}));

class APIError extends Error {
  constructor(statusCode, json) {
    super(`${statusCode} - ${json?.message}`);
    this.statusCode = statusCode;
    this.json = json;
  }
}
class RateLimitExceededError extends Error {}

const calls = [];
let createContact;
let updateContact;

mock.module("loops", () => ({
  APIError,
  RateLimitExceededError,
  LoopsClient: class {
    createContact(args) {
      calls.push(["create", args.email]);
      return createContact(args);
    }
    updateContact(args) {
      calls.push(["update", args.email, args.properties]);
      return updateContact(args);
    }
  },
}));

process.env.LOOPS_API_KEY = "test-key";
const { addContactWithLoops } = await import("../services/emails/loops.ts");

beforeEach(() => {
  calls.length = 0;
  createContact = async () => ({ success: true, id: "c1" });
  updateContact = async () => ({ success: true, id: "c1" });
});

describe("addContactWithLoops", () => {
  test("updates the contact when the email is already in the audience", async () => {
    createContact = async () => {
      throw new APIError(409, { success: false, message: "Email is already in your audience." });
    };

    const res = await addContactWithLoops("ada@example.test", "signed-users", { is_org_admin: true });

    expect(res).toEqual({ success: true, id: "c1" });
    expect(calls.map((c) => c[0])).toEqual(["create", "update"]);
    expect(calls[1][2]).toMatchObject({ userGroup: "signed-users", is_org_admin: true });
  });

  test("retries once after a rate limit", async () => {
    let attempts = 0;
    createContact = async () => {
      attempts += 1;
      if (attempts === 1) throw new RateLimitExceededError("Rate limit");
      return { success: true, id: "c2" };
    };

    expect(await addContactWithLoops("grace@example.test")).toEqual({ success: true, id: "c2" });
    expect(attempts).toBe(2);
  });

  test("other failures still resolve to null without updating", async () => {
    createContact = async () => {
      throw new APIError(400, { success: false, message: "Invalid email" });
    };

    expect(await addContactWithLoops("bad@example.test")).toBeNull();
    expect(calls.map((c) => c[0])).toEqual(["create"]);
  });
});
