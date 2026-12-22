import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let answerTypesForContent;
let answerTypeSupportsContent;
let TimeRangeTimeline;
let VideoAnnotationControls;

before(async () => {
  server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false }, appType: "custom" });
  ({ answerTypesForContent, answerTypeSupportsContent } = await server.ssrLoadModule("/src/pages/tasks/taskWizardHelpers.ts"));
  ({ TimeRangeTimeline } = await server.ssrLoadModule("/src/components/media-annotation/TimeRangeTimeline.tsx"));
  ({ VideoAnnotationControls } = await server.ssrLoadModule("/src/components/media-annotation/VideoAnnotationControls.tsx"));
});

after(async () => { await server?.close(); });

test("wizard offers only annotation types supported by the content", () => {
  for (const [content, expected] of [
    ["text", []], ["image", ["box_annotation"]], ["audio", ["range_annotation"]],
    ["video", ["box_annotation", "range_annotation"]],
  ]) {
    assert.deepEqual(answerTypesForContent(content).filter((type) => type.includes("annotation")), expected);
  }
  assert.equal(answerTypeSupportsContent("annotation", "video"), true);
  assert.equal(answerTypeSupportsContent("annotation", "text"), false);
});

test("video controls separate ranges and boxes while legacy tasks retain both", () => {
  const props = {
    resourceId: "video", items: [], tracks: [], regions: [], label: "Speech",
    duration: 10, currentTime: 0, readOnly: false, selectedTrackId: "",
    interpolation: "hold", setSelectedTrackId() {}, setInterpolation() {}, onChange() {},
  };
  const render = (mode) => renderToStaticMarkup(createElement(VideoAnnotationControls, { ...props, mode }));
  assert.match(render("box"), /Between keyframes/);
  assert.doesNotMatch(render("box"), /Label a time range/);
  assert.match(render("range"), /Label a time range/);
  assert.doesNotMatch(render("range"), /Between keyframes|draw a box/);
  assert.match(render("both"), /Between keyframes/);
  assert.match(render("both"), /Label a time range/);
});

test("audio and video ranges display saved transcription in editable and review views", () => {
  for (const kind of ["audio_region", "video_region"]) {
    const props = {
      resourceId: "media", kind, label: "Speech", duration: 10, currentTime: 0,
      items: [{ id: "one", resource_id: "media", kind, label: "Speech", start_seconds: 1, end_seconds: 2, text: "Hello, world!" }],
      onChange() {},
    };
    const editable = renderToStaticMarkup(createElement(TimeRangeTimeline, { ...props, readOnly: false }));
    const review = renderToStaticMarkup(createElement(TimeRangeTimeline, { ...props, readOnly: true }));
    assert.match(editable, /Text \/ transcription/);
    assert.match(editable, /Hello, world!/);
    assert.match(review, /readOnly=""/i);
    assert.match(review, /Hello, world!/);
  }
});
