/**
 * Browser calls to the model router (OpenRouter by default).
 *
 * The MCP tool `get_llm_key` returns `{key, base_url, model}`. This module
 * posts OpenAI-compatible chat/completions and reads `choices[0].message.content`
 * plus `usage.prompt_tokens` / `usage.completion_tokens`.
 */

export interface LlmRoute {
  key: string;
  base_url: string;
  model: string;
}

export interface ChatUsage {
  input_tokens: number;
  output_tokens: number;
  model: string;
}

export interface ChatResult {
  text: string;
  usage: ChatUsage;
}

const APP_REFERER = "https://taxsort-app.pages.dev";
const APP_TITLE = "TaxSort";

export function chatCompletionsUrl(baseUrl: string): string {
  return `${baseUrl.replace(/\/$/, "")}/chat/completions`;
}

export function parseChatCompletion(data: unknown, fallbackModel: string): ChatResult {
  const body = data && typeof data === "object" ? (data as Record<string, unknown>) : {};
  const choices = Array.isArray(body.choices) ? body.choices : [];
  const first = choices[0] && typeof choices[0] === "object" ? (choices[0] as Record<string, unknown>) : {};
  const message = first.message && typeof first.message === "object"
    ? (first.message as Record<string, unknown>)
    : {};
  const text = typeof message.content === "string" ? message.content : "";
  const usage = body.usage && typeof body.usage === "object" ? (body.usage as Record<string, unknown>) : {};
  return {
    text,
    usage: {
      input_tokens: Number(usage.prompt_tokens ?? 0) || 0,
      output_tokens: Number(usage.completion_tokens ?? 0) || 0,
      model: typeof body.model === "string" && body.model ? body.model : fallbackModel,
    },
  };
}

export function errorMessageFromBody(status: number, body: unknown): string {
  if (body && typeof body === "object") {
    const err = (body as Record<string, unknown>).error;
    if (err && typeof err === "object") {
      const message = (err as Record<string, unknown>).message;
      if (typeof message === "string" && message) return `${status} ${message}`;
    }
    if (typeof err === "string" && err) return `${status} ${err}`;
  }
  return `${status}`;
}

export function isUnfundedOrAuthError(message: string): boolean {
  const low = message.toLowerCase();
  return (
    low.includes("402") ||
    low.includes("401") ||
    low.includes("403") ||
    low.includes("credit balance") ||
    low.includes("insufficient credit") ||
    low.includes("more credits")
  );
}

export async function chatComplete(
  route: LlmRoute,
  opts: { system: string; user: string; max_tokens: number },
): Promise<ChatResult> {
  const resp = await fetch(chatCompletionsUrl(route.base_url), {
    method: "POST",
    headers: {
      Authorization: `Bearer ${route.key}`,
      "Content-Type": "application/json",
      "HTTP-Referer": APP_REFERER,
      "X-Title": APP_TITLE,
    },
    body: JSON.stringify({
      model: route.model,
      max_tokens: opts.max_tokens,
      messages: [
        { role: "system", content: opts.system },
        { role: "user", content: opts.user },
      ],
    }),
  });

  let body: unknown = null;
  try {
    body = await resp.json();
  } catch {
    body = null;
  }

  if (!resp.ok) {
    throw new Error(errorMessageFromBody(resp.status, body));
  }
  return parseChatCompletion(body, route.model);
}

export function routeFromKeyResult(result: unknown): LlmRoute | null {
  if (!result || typeof result !== "object") return null;
  const r = result as Record<string, unknown>;
  if (typeof r.key !== "string" || !r.key) return null;
  const base_url = typeof r.base_url === "string" && r.base_url
    ? r.base_url
    : "https://openrouter.ai/api/v1";
  const model = typeof r.model === "string" && r.model ? r.model : "x-ai/grok-4.5";
  return { key: r.key, base_url, model };
}
