import { describe, expect, mock, test } from "bun:test";

// Where resource pages live: '' is the web app itself, a URL is another site
// (the React package with a siteUrl), null is unknown (no siteUrl).
let site = "";
mock.module("@/lib/library/resourceSite", () => ({ resourceSiteBase: () => site }));
mock.module("@services/config/config", () => ({
  getUriWithOrg: (slug, path) => `https://${slug}.learnhouse.test${path}`,
}));

const {
  EMBED_KINDS,
  buildEmbedUrl,
  buildResourceUrl,
  isEmbedKind,
  resourceEmbedPath,
  resourceFrameUrl,
  resourceLinkUrl,
  resourcePath,
} = await import("../lib/library/resourceEmbed.ts");

describe("resource pages", () => {
  test("each kind has its page, with the prefix it uses", () => {
    expect(resourcePath("course", "course_1")).toBe("/course/1");
    expect(resourcePath("podcast", "podcast_2")).toBe("/podcast/2");
    expect(resourcePath("community", "community_3")).toBe("/community/3");
    expect(resourcePath("board", "board_4")).toBe("/board/4");
    expect(resourcePath("playground", "playground_5")).toBe("/playground/playground_5");
    expect(resourcePath("media", "media_6")).toBeNull();
    expect(resourcePath("course", "")).toBeNull();
  });

  test("buildResourceUrl puts the page on the org's site", () => {
    expect(buildResourceUrl("course", "course_1", "acme")).toBe("https://acme.learnhouse.test/course/1");
    expect(buildResourceUrl("media", "media_1", "acme")).toBeNull();
  });

  test("buildEmbedUrl strips the site's menus, except on boards which have none", () => {
    expect(buildEmbedUrl("course", "/course/1")).toBe("/course/1?chrome=none");
    expect(buildEmbedUrl("course", "/course/1?x=1")).toBe("/course/1?x=1&chrome=none");
    expect(buildEmbedUrl("board", "/board/4")).toBe("/board/4");
  });
});

describe("embeds", () => {
  test("only plays and podcasts have an embed any site may frame", () => {
    expect([...EMBED_KINDS]).toEqual(["playground", "podcast"]);
    expect(isEmbedKind("playground")).toBe(true);
    expect(isEmbedKind("podcast")).toBe(true);
    for (const kind of ["course", "community", "board", "media", "", null, undefined]) expect(isEmbedKind(kind)).toBe(false);
  });

  test("resourceEmbedPath: plays keep their uuid, podcasts drop the prefix, the slug is escaped", () => {
    expect(resourceEmbedPath("playground", "playground_5", "acme")).toBe("/embed/acme/play/playground_5");
    expect(resourceEmbedPath("podcast", "podcast_2", "acme")).toBe("/embed/acme/podcast/2");
    expect(resourceEmbedPath("podcast", "2", "a b")).toBe("/embed/a%20b/podcast/2");
    expect(resourceEmbedPath("course", "course_1", "acme")).toBeNull();
    expect(resourceEmbedPath("playground", "", "acme")).toBeNull();
    expect(resourceEmbedPath("playground", "playground_5", "")).toBeNull();
  });
});

describe("in the web app (same site)", () => {
  test("plays and podcasts frame their embed; other kinds frame their own page without menus", () => {
    site = "";
    expect(resourceFrameUrl("playground", "playground_5", "acme")).toBe("/embed/acme/play/playground_5");
    expect(resourceFrameUrl("podcast", "podcast_2", "acme")).toBe("/embed/acme/podcast/2");
    expect(resourceFrameUrl("course", "course_1", "acme")).toBe("https://acme.learnhouse.test/course/1?chrome=none");
    expect(resourceFrameUrl("board", "board_4", "acme")).toBe("https://acme.learnhouse.test/board/4");
    expect(resourceFrameUrl("media", "media_6", "acme")).toBeNull();
    expect(resourceFrameUrl("playground", "playground_5", "")).toBeNull();
  });

  test("links go to the resource's page on the org's site", () => {
    site = "";
    expect(resourceLinkUrl("playground", "playground_5", "acme")).toBe("https://acme.learnhouse.test/playground/playground_5");
    expect(resourceLinkUrl("playground", "playground_5", "")).toBeNull();
  });
});

describe("on another site (React package)", () => {
  test("plays and podcasts frame the embed from the LearnHouse site", () => {
    site = "https://learn.acme.com";
    expect(resourceFrameUrl("playground", "playground_5", "acme")).toBe("https://learn.acme.com/embed/acme/play/playground_5");
    expect(resourceFrameUrl("podcast", "podcast_2", "acme")).toBe("https://learn.acme.com/embed/acme/podcast/2");
  });

  test("courses, communities and boards are never framed there: they show as cards", () => {
    site = "https://learn.acme.com";
    for (const kind of ["course", "community", "board"]) expect(resourceFrameUrl(kind, `${kind}_1`, "acme")).toBeNull();
  });

  test("links point at the LearnHouse site", () => {
    site = "https://learn.acme.com";
    expect(resourceLinkUrl("board", "board_4", "acme")).toBe("https://learn.acme.com/board/4");
    expect(resourceLinkUrl("media", "media_6", "acme")).toBeNull();
  });

  test("without a site URL nothing is framed or linked", () => {
    site = null;
    expect(resourceFrameUrl("playground", "playground_5", "acme")).toBeNull();
    expect(resourceLinkUrl("playground", "playground_5", "acme")).toBeNull();
  });
});
