import assert from "node:assert/strict";
import test from "node:test";
import { userUpdatePayload, validateUserFields } from "../src/lib/userValidation.ts";

test("profile updates use the backend password field", () => {
  assert.deepEqual(userUpdatePayload("new_name-123", "ExamplePassword123!"), {
    username: "new_name-123",
    plain_password: "ExamplePassword123!",
  });
  assert.deepEqual(userUpdatePayload("", "ExamplePassword123!"), {
    plain_password: "ExamplePassword123!",
  });
});

test("profile validation accepts backend username characters and rejects invalid input", () => {
  assert.deepEqual(validateUserFields("new_name-123", "ExamplePassword123!", "ExamplePassword123!"), {
    username: "", password: "", confirmPassword: "",
  });
  assert.ok(validateUserFields("invalid name", "weak", "different").username);
  assert.ok(validateUserFields("invalid name", "weak", "different").password);
  assert.ok(validateUserFields("invalid name", "weak", "different").confirmPassword);
});
