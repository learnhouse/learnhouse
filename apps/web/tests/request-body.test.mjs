import { describe, expect, test } from "bun:test";

import { RequestBodyWithAuthHeader } from "../services/utils/ts/requests.ts";

describe("RequestBodyWithAuthHeader", () => {
  test("every method that can carry data sends it", () => {
    for (const method of ["POST", "PUT", "PATCH", "DELETE"]) {
      const init = RequestBodyWithAuthHeader(method, { favorite: false, folder_uuid: null }, null, "t");
      expect([method, init.body]).toEqual([method, '{"favorite":false,"folder_uuid":null}']);
      expect(new Request("https://example.com", init).method).toBe(method);
    }
  });

  test("no data means no body", () => {
    for (const method of ["GET", "POST", "PUT", "PATCH", "DELETE"]) {
      expect(RequestBodyWithAuthHeader(method, null, null, "t").body ?? null).toBeNull();
      expect(RequestBodyWithAuthHeader(method, undefined, null, "t").body ?? null).toBeNull();
    }
  });

  test("GET and HEAD never get one, or fetch would throw", () => {
    for (const method of ["GET", "HEAD"]) {
      const init = RequestBodyWithAuthHeader(method, { a: 1 }, null, "t");
      expect(init.body).toBeNull();
      expect(() => new Request("https://example.com", init)).not.toThrow();
    }
  });
});
