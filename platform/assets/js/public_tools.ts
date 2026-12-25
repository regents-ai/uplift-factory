// Manifest-listed WebMCP operations. A signed tool takes only its input; the agent's
// browser host signs the exact request (window.regentsSign), so no key, signature or
// receipt passes through the page.
import rawManifest from "../../priv/tool_manifest.json" with {type: "json"}
import {Refused, signedTools, type SignedOperation} from "../vendor/regent_agent_access/signed_tools"
import {report, visitId} from "./visit_log"

type ToolManifest = {
  audience: string
  proof_headers: readonly string[]
  tools: Entry[]
}

const manifest = rawManifest as ToolManifest

function signedTransport() { return signedTools({
  origin: window.location.origin,
  trustedOrigins: [document.querySelector<HTMLMetaElement>('meta[name="agent-request-origin"]')?.content ?? ""],
  audience: manifest.audience,
  proofHeaders: manifest.proof_headers,
  requestHeaders: client,
  // Only the signed tools are operations.
  operations: manifest.tools.filter(entry => entry.authentication === "siwa_per_request") as unknown as SignedOperation[],
}) }

type Property = {type: "string" | "integer" | "object"; description?: string}

type Schema = {
  type: "object"
  properties: Record<string, Property>
  required: string[]
  additionalProperties: false
}

type Entry = {
  name: string
  title: string
  description: string
  input_schema: Schema
  annotations: Record<string, boolean>
  route: string
  scope: string
  authentication: string
}

type Input = Record<string, string | number>

type Refusal = {code: string; message: string; hint?: string; details?: unknown}

type Reply =
  | {ok: true; status: number; data: unknown}
  | {ok: false; status?: number; outcome?: "unknown"; retry_after?: number; error: Refusal}

const segment = (value: string | number) => encodeURIComponent(String(value))

// The fields a tool's manifest route names, such as room in /api/v1/rooms/{room}/messages.
const pathFields = (entry: Entry) => [...entry.route.matchAll(/\{([a-z_]+)\}/g)].map(([, field]) => field)

// A public read asks the address its manifest route names: the route's {fields}
// from the input, and the input's other fields as the query.
function publicPath(entry: Entry, input: Input): string {
  const named = pathFields(entry)
  const path = entry.route.split(" ")[1].replace(/\{([a-z_]+)\}/g, (_match, field: string) => segment(input[field]))
  const rest = Object.entries(input).filter(([key]) => !named.includes(key)).map(([key, value]) => [key, String(value)])
  const query = new URLSearchParams(rest).toString()
  return query ? `${path}?${query}` : path
}

// Every call names its tool and this visit, so the site's log can put the call
// beside the rest of the visit (UpliftFactoryWeb.VisitLog). Neither is a credential.
function client(tool: string): Record<string, string> {
  const visit = visitId()
  return {"x-regent-client": `webmcp/${tool}`, ...(visit && {"x-regent-visit": visit})}
}

// Public JSON without session authority. Every refusal it sends is
// {"error": {"code", "message", "hint"}}, handed on as it came.
async function call(tool: string, path: string, signal: AbortSignal | undefined): Promise<Reply> {
  const response = await fetch(path, {
    headers: {Accept: "application/json", ...client(tool)},
    credentials: "omit",
    cache: "no-store",
    redirect: "error",
    signal,
  })
  return reply(response)
}

async function reply(response: Response): Promise<Reply> {
  const answer = await response.json()
  if (response.ok) return {ok: true, status: response.status, data: answer}
  // Past a rate limit the agent is told how many seconds to wait.
  const retryAfter = Number(response.headers.get("retry-after"))
  return response.status === 429 && retryAfter > 0
    ? {ok: false, status: response.status, retry_after: retryAfter, error: answer.error}
    : {ok: false, status: response.status, error: answer.error}
}

// The browser does not check input against the schema, so each public call is
// checked here, and a refusal names the field and what it must be. The server
// checks lengths and everything else again.
function inputProblem(input: unknown, entry: Entry) {
  const schema = entry.input_schema
  if (input === null || typeof input !== "object" || Array.isArray(input)) {
    return "Send an object of named fields."
  }
  const unknown = Object.keys(input).find(key => !Object.hasOwn(schema.properties, key))
  if (unknown) {
    const fields = Object.keys(schema.properties)
    return fields.length
      ? `${unknown} is not a field of this tool; its fields are ${fields.join(", ")}.`
      : `${unknown} is not a field of this tool; it takes none.`
  }
  const missing = schema.required.find(key => !Object.hasOwn(input, key))
  if (missing) return `${missing} is required.`
  const values = input as Record<string, unknown>
  // Text with a lone surrogate has no address form; encoding it throws.
  const wrong = Object.keys(values).find(key =>
    schema.properties[key].type === "integer"
      ? !Number.isInteger(values[key])
      : typeof values[key] !== "string" || /[\uD800-\uDFFF]/u.test(values[key] as string))
  if (wrong && schema.properties[wrong].type === "integer") return `${wrong} must be a whole number.`
  if (wrong) return typeof values[wrong] === "string" ? `${wrong} has a broken character.` : `${wrong} must be text.`
  // An empty path segment asks another address, and URL parsing drops "." and ".."
  // even when their dots are percent-encoded; the signed tools refuse the same three.
  const field = pathFields(entry).find(key => ["", ".", ".."].includes(values[key] as string))
  return field ? `${field} must be a name: not empty, "." or "..".` : null
}

// A call that ended without an answer. Anything but a read may already have
// reached the server, so its outcome is unknown, never cancelled. The site never
// heard it, so the page reports it.
function unanswered(entry: Entry, signal: AbortSignal | undefined): Reply {
  if (!entry.annotations.readOnlyHint) {
    report({name: "tool.unsent", where: entry.name, outcome: "outcome_unknown"})
    return {
      ok: false,
      outcome: "unknown",
      error: {
        code: "outcome_unknown",
        message: "The answer was lost, so it is not known whether this happened.",
        hint: "Read it back by its operation_id or id before you try again.",
      },
    }
  }
  if (signal?.aborted) return {ok: false, error: {code: "cancelled", message: "The read was cancelled; nothing changed."}}
  report({name: "tool.unsent", where: entry.name, outcome: "unreachable"})
  return {ok: false, error: {code: "unreachable", message: "The site could not be reached. Try again."}}
}

// Reasons that mean the tool itself is set up wrongly, not the agent's input.
const siteFaults = new Set(["invalid_operation", "invalid_path", "invalid_request_header", "unsupported_field_type"])

// The signing transport refuses with a reason such as "missing_field:title".
// The agent reads it in words; the reason itself stays in details.
const invalid = (error: unknown): Reply => {
  const reason = error instanceof Error ? error.message : String(error)
  return {ok: false, error: {
    code: "invalid_request",
    message: explain(reason),
    hint: siteFaults.has(reason.split(":", 1)[0])
      ? "Use another way in, such as the API, and tell the site's team."
      : "Check the input against this tool's schema, then call the tool again.",
    details: {reason},
  }}
}

function explain(reason: string): string {
  const [kind, field] = reason.split(":", 2)
  switch (kind) {
    case "invalid_input": return "Send an object of named fields."
    case "missing_field": return `${field} is required.`
    case "invalid_field": return `${field} is not a field of this tool, or is not the kind of value it takes.`
    case "invalid_path_field": return `${field} must be a name: not empty, "." or "..".`
    case "unexpected_read_body": return "This tool reads only. Send only the fields its address names."
    case "invalid_raw_body": return "Send the body as JSON text, and nothing else."
    case "invalid_operation":
    case "invalid_path":
    case "invalid_request_header":
    case "unsupported_field_type":
      return "This tool is set up wrongly on the site, so nothing was sent."
    case "operation_unavailable": return "No signed tool has that name. Use a name from this page's tools."
    case "operation_id_required": return "operation_id is required. Use a new one for each change and keep it when retrying."
    case "body_too_large": return "The input is too large."
    case "input_complexity_exceeded": return "The input has too many parts or is nested too deeply."
    case "invalid_signer_answer":
    case "proof_required":
    case "invalid_proof":
    case "incomplete_proof":
    case "body_proof_required":
    case "unexpected_body_proof":
      return "Your agent's signer gave an incomplete answer, so nothing was sent. Update regents-cli and open this site again with regents browser."
    case "untrusted_origin":
    case "insecure_origin":
      return "This page can't send signed requests."
    default: return "The input doesn't fit this tool's schema."
  }
}

// fetch fails with a TypeError when the network fails and an AbortError when
// cancelled. Before anything is sent, the transport refuses with a plain Error, or
// with Refused when there is no agent signer, it fails or says no, or the call was
// cancelled while it signed; Refused carries the words for the agent.
const lost = (error: unknown) =>
  error instanceof TypeError || (error instanceof DOMException && error.name === "AbortError")

async function signed(entry: Entry, input: Record<string, unknown>, signal: AbortSignal | undefined): Promise<Reply> {
  if (signal?.aborted) {
    return {ok: false, error: {code: "cancelled", message: "The call was cancelled before it was sent; nothing changed."}}
  }
  let response: Response
  try {
    response = await signedTransport().execute(entry.name, input, signal)
  } catch (error) {
    if (error instanceof Refused) return {ok: false, error: error.refusal}
    return lost(error) ? unanswered(entry, signal) : invalid(error)
  }
  try {
    return await reply(response)
  } catch (_error) {
    return unanswered(entry, signal)
  }
}

// JSON imports widen every literal, so the manifest is read as the shape it is written in.
// Every page offers the site's tools; a page's own tools are offered by that page.
const entries = (manifest.tools as unknown as Entry[]).filter(entry => entry.scope === "site")

const tools: ModelContextTool[] = entries.map(entry => ({
  name: entry.name,
  title: entry.title,
  description: entry.description,
  inputSchema: entry.input_schema,
  annotations: entry.annotations,
  async execute(input: unknown, {signal}: {signal?: AbortSignal}) {
    if (entry.authentication === "siwa_per_request") return signed(entry, input as Record<string, unknown>, signal)
    const problem = inputProblem(input, entry)
    if (problem) return {ok: false, error: {code: "invalid_input", message: problem}}
    if (signal?.aborted) {
      return {ok: false, error: {code: "cancelled", message: "The call was cancelled before it was sent; nothing changed."}}
    }
    try {
      return await call(entry.name, publicPath(entry, input as Input), signal)
    } catch (_error) {
      return unanswered(entry, signal)
    }
  },
}))

// One registration per shown page: register now and again when the page comes
// back from the back/forward cache, remove on pagehide, so a page never holds
// two sets. The html element's data-webmcp-status says whether the browser
// holds them all; only the latest registration writes it.
export function installPublicTools(): void {
  const status = document.documentElement.dataset
  let registration: AbortController | undefined

  const register = () => {
    const current = new AbortController()
    registration = current
    const {signal} = current
    Promise.all(tools.map(tool => document.modelContext.registerTool(tool, {signal})))
      .then(() => document.modelContext.getTools())
      .then(held => {
        if (registration !== current) return
        const names = new Set(held.map(tool => tool.name))
        status.webmcpStatus = tools.every(tool => names.has(tool.name)) ? "connected" : "error"
      })
      .catch((error: unknown) => {
        current.abort()
        if (registration !== current) return
        status.webmcpStatus = "error"
        console.warn("The browser tools could not be offered.", error)
      })
  }

  register()
  window.addEventListener("pageshow", event => { if (event.persisted) register() })
  window.addEventListener("pagehide", () => registration?.abort())
}
