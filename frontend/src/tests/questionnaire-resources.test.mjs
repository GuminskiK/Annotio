import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let TaskQuestionnaireFields;
let TaskAssignmentSurface;
let matchDraftFiles;

before(async () => {
  server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false }, appType: "custom" });
  ({ TaskQuestionnaireFields } = await server.ssrLoadModule("/src/pages/tasks/TaskQuestionnaireFields.tsx"));
  ({ default: TaskAssignmentSurface } = await server.ssrLoadModule("/src/components/TaskAssignmentSurface.tsx"));
  ({ matchDraftFiles } = await server.ssrLoadModule("/src/pages/tasks/taskWizardHelpers.ts"));
});

after(async () => {
  await server?.close();
});

test("questionnaire editor displays each reference beside its own question", () => {
  const questions = [
    { id: "one", prompt: "First", answer_type: "text", options: "", referenceFile: { id: "a", file: { name: "one.png", size: 1024 } }, sourceResource: null },
    { id: "two", prompt: "Second", answer_type: "text", options: "", referenceFile: null, sourceResource: { id: "b", original_name: "two.mp4" } },
  ];
  const html = renderToStaticMarkup(createElement(TaskQuestionnaireFields, {
    questions, setQuestions() {}, updateQuestion() {}, uploading: false,
  }));
  const first = html.indexOf("Question 1");
  const second = html.indexOf("Question 2");
  assert.ok(first < html.indexOf("one.png") && html.indexOf("one.png") < second);
  assert.ok(second < html.indexOf("two.mp4"));
  assert.equal((html.match(/Reference image or video/g) || []).length, 2);
});

test("assignment displays each uploaded reference under its question", () => {
  const view = {
    assignment_id: "assignment", task_id: "task", status: "reserved", expires_at: "",
    task_content_type: "questionnaire", task_answer_type: "questionnaire",
    data_json: { questions: [
      { id: "one", prompt: "First", answer_type: "text" },
      { id: "two", prompt: "Second", answer_type: "text" },
    ] },
    resource_files: [
      { id: "a", question_key: "one", original_name: "one.png", content_type: "image/png", url: "/one.png" },
      { id: "b", question_key: "two", original_name: "two.mp4", content_type: "video/mp4", url: "/two.mp4" },
    ],
    result_files: [],
  };
  const html = renderToStaticMarkup(createElement(TaskAssignmentSurface, {
    view, review: false, onSubmit: async () => {},
  }));
  const first = html.indexOf("1. First");
  const second = html.indexOf("2. Second");
  assert.ok(first >= 0 && first < html.indexOf('alt="one.png"') && html.indexOf('alt="one.png"') < second);
  assert.ok(second < html.indexOf('src="/two.mp4"'));
  assert.doesNotMatch(html, /<p class="text-xs text-muted-foreground">text<\/p>/);
});

test("dispute review shows both reasons and separate resolution decisions", () => {
  const view = {
    assignment_id: "assignment", task_id: "task", status: "DISPUTED", expires_at: "",
    task_content_type: "text", task_answer_type: "text",
    data_json: { instruction: "Review this answer" },
    resource_files: [], result_files: [],
    result_data_json: { answer: "The submitted answer" },
  };
  const html = renderToStaticMarkup(createElement(TaskAssignmentSurface, {
    view, review: true, onSubmit: async () => {},
    disputeContext: {
      rejectionReason: "The answer is incomplete.",
      workerReason: "The answer meets the requirements.",
    },
    onResolveDispute: async () => {},
  }));
  assert.match(html, /The answer is incomplete\./);
  assert.match(html, /The answer meets the requirements\./);
  assert.match(html, /Uphold rejection/);
  assert.match(html, /Accept worker appeal/);
  assert.match(html, /The submitted answer/);
  const reasonPosition = html.indexOf("The answer is incomplete.");
  const taskContentPosition = html.indexOf("Review this answer");
  assert.ok(reasonPosition >= 0 && reasonPosition < taskContentPosition);
});

test("upload recovery retains the question associated with each matched file", () => {
  const files = [
    { name: "one.png", size: 2, lastModified: 1, type: "image/png" },
    { name: "two.png", size: 2, lastModified: 1, type: "image/png" },
  ];
  const draft = { version: 1, entries: [
    { ...files[0], taskId: "task", uploadToken: "a", questionKey: "one" },
    { ...files[1], taskId: "task", uploadToken: "b", questionKey: "two" },
  ] };
  assert.deepEqual(matchDraftFiles([...files].reverse(), draft).map(({ entry }) => entry.questionKey), ["two", "one"]);
});
