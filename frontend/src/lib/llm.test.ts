import { test } from "node:test";
import assert from "node:assert/strict";
import {
  chatCompletionsUrl,
  errorMessageFromBody,
  isUnfundedOrAuthError,
  parseChatCompletion,
  routeFromKeyResult,
} from "./llm.ts";

test("chat completions URL is the OpenAI-compatible path under the route base", () => {
  assert.equal(
    chatCompletionsUrl("https://openrouter.ai/api/v1"),
    "https://openrouter.ai/api/v1/chat/completions",
  );
  assert.equal(
    chatCompletionsUrl("https://openrouter.ai/api/v1/"),
    "https://openrouter.ai/api/v1/chat/completions",
  );
});

test("parseChatCompletion reads OpenRouter content and token usage", () => {
  const parsed = parseChatCompletion(
    {
      model: "x-ai/grok-4.5",
      choices: [{ message: { content: '[{"ok":true}]' } }],
      usage: { prompt_tokens: 12, completion_tokens: 34 },
    },
    "fallback",
  );
  assert.equal(parsed.text, '[{"ok":true}]');
  assert.equal(parsed.usage.input_tokens, 12);
  assert.equal(parsed.usage.output_tokens, 34);
  assert.equal(parsed.usage.model, "x-ai/grok-4.5");
});

test("parseChatCompletion stays graceful on a missing or unknown shape", () => {
  const parsed = parseChatCompletion({}, "x-ai/grok-4.5");
  assert.equal(parsed.text, "");
  assert.equal(parsed.usage.input_tokens, 0);
  assert.equal(parsed.usage.model, "x-ai/grok-4.5");
});

test("402 insufficient credits is treated as unfunded", () => {
  const msg = errorMessageFromBody(402, { error: { message: "Insufficient credits" } });
  assert.equal(msg, "402 Insufficient credits");
  assert.equal(isUnfundedOrAuthError(msg), true);
});

test("routeFromKeyResult needs a key and fills OpenRouter defaults", () => {
  assert.equal(routeFromKeyResult({ key: null }), null);
  const route = routeFromKeyResult({ key: "sk-or-test" });
  assert.ok(route);
  assert.equal(route?.base_url, "https://openrouter.ai/api/v1");
  assert.equal(route?.model, "x-ai/grok-4.5");
});
