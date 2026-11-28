// A piece's folio: which tab a URL opens, and which view each tab is.
import { expect, test } from "@playwright/test";

import {
  currentTab,
  folioHref,
  keepsViews,
  layoutForTab,
  scoreHref,
  scoreRoute,
  tabsFor,
} from "../../src/lib/folio.js";

test("a score URL names its tab, and the bare URL and an unknown name name none", () => {
  expect(scoreRoute("#/score/7")).toEqual({ id: 7, tab: null });
  for (const tab of ["read", "play", "proof", "practice"]) {
    expect(scoreRoute(`#/score/7/${tab}`)).toEqual({ id: 7, tab });
    expect(scoreRoute(`#/score/7/${tab}?setlist=3`)).toEqual({ id: 7, tab });
  }
  expect(scoreRoute("#/score/7?setlist=3")).toEqual({ id: 7, tab: null });
  expect(scoreRoute("#/score/7/staff")).toEqual({ id: 7, tab: null });
  expect(scoreRoute("#/setlists/7")).toBeNull();
  expect(scoreRoute("#/")).toBeNull();
  expect(scoreRoute(undefined)).toBeNull();
});

test("a PDF has all four tabs, and a notation file only Play and Practice", () => {
  expect(tabsFor("pdf")).toEqual(["read", "play", "proof", "practice"]);
  expect(tabsFor("musicxml")).toEqual(["play", "practice"]);
  expect(tabsFor("gp")).toEqual(["play", "practice"]);
  expect(tabsFor("pdf", true)).toEqual(["read", "practice"]);
});

test("Read is the page, Play the staff and Proof the two side by side", () => {
  expect(layoutForTab("read")).toBe("pdf");
  expect(layoutForTab("play")).toBe("staff");
  expect(layoutForTab("proof")).toBe("side");
  expect(layoutForTab("practice")).toBeNull();
  expect(layoutForTab(null)).toBeNull();
});

test("the tab on screen follows the URL, falls back to Play, and with none named follows the view", () => {
  expect(currentTab("proof", "pdf", "pdf")).toBe("proof");
  expect(currentTab("practice", "musicxml", null)).toBe("practice");
  // A notation file has no page to read or check.
  expect(currentTab("read", "musicxml", null)).toBe("play");
  expect(currentTab("proof", "musicxml", null)).toBe("play");
  expect(currentTab(null, "musicxml", null)).toBe("play");
  // The bare URL: whichever view was last chosen.
  expect(currentTab(null, "pdf", "pdf")).toBe("read");
  expect(currentTab(null, "pdf", "staff")).toBe("play");
  expect(currentTab(null, "pdf", "side")).toBe("proof");
  expect(currentTab(null, "pdf", null)).toBe("read");
  // A display-only PDF has only its page.
  expect(currentTab("play", "pdf", "staff", true)).toBe("read");
  expect(currentTab(null, "pdf", "side", true)).toBe("read");
  expect(currentTab("practice", "pdf", null, true)).toBe("practice");
});

test("moving between the views of one score keeps them; Practice or another score does not", () => {
  expect(keepsViews("#/score/7", "#/score/7/play")).toBe(true);
  expect(keepsViews("#/score/7/read", "#/score/7/proof?setlist=3")).toBe(true);
  expect(keepsViews("#/score/7/play", "#/score/7/practice")).toBe(false);
  expect(keepsViews("#/score/7/practice", "#/score/7/play")).toBe(false);
  expect(keepsViews("#/score/7/play", "#/score/8/play")).toBe(false);
  expect(keepsViews("#/score/7/play", "#/")).toBe(false);
  expect(keepsViews("#/", "#/score/7")).toBe(false);
});

test("a tab's URL keeps the walk it is part of", () => {
  expect(scoreHref(7)).toBe("#/score/7");
  expect(scoreRoute(scoreHref(7))).toEqual({ id: 7, tab: null });
  expect(folioHref(7, "read")).toBe("#/score/7/read");
  expect(folioHref(7, "practice", 3)).toBe("#/score/7/practice?setlist=3");
});
