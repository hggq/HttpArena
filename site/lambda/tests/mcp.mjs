// Read-only checks of mcp/, the review rules over the Model Context Protocol:
//   node tests/mcp.mjs https://http-arena.com/
// It only calls tools that read, so it is safe against the live lambda.

const base = new URL(process.argv[2] ?? "http://localhost:8080/");
const endpoint = new URL("mcp", base);

let failed = 0;
let id = 0;

async function rpc(method, params) {
    const response = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18" },
        body: JSON.stringify({ jsonrpc: "2.0", id: ++id, method, params })
    });

    const text = await response.text();

    // an answer may come as one JSON document or as a server-sent event carrying it
    const json = text.trimStart().startsWith("{") ? text : text.split("\n").filter((l) => l.startsWith("data:")).map((l) => l.slice(5)).join("");

    return JSON.parse(json);
}

async function call(name, args) {
    const answer = await rpc("tools/call", { name, arguments: args });
    const result = answer.result ?? {};
    return { error: answer.error?.message ?? (result.isError ? result.content?.[0]?.text : null), text: result.content?.map((c) => c.text).join("\n") ?? "" };
}

async function check(name, run) {
    try {
        const problem = await run();
        console.log(`${problem ? "FAIL" : "ok  "} ${name}${problem ? `: ${problem}` : ""}`);
        if (problem) failed++;
    } catch (e) {
        console.log(`FAIL ${name}: ${e.message}`);
        failed++;
    }
}

const has = (text, ...parts) => parts.filter((p) => !text.includes(p)).map((p) => `no "${p}"`).join(", ") || null;

const meta = JSON.stringify({
    display_name: "sample", language: "Go", engine: "net/http", type: "flagship", mode: "standard",
    description: "A sample entry.", repo: "https://github.com/example/sample", enabled: true,
    tests: ["baseline", "json-tls", "static-h2"], maintainers: ["someone"]
});

await check("it says who it is and what to call first", async () => {
    const answer = await rpc("initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "mcp.mjs", version: "1" } });
    return answer.result?.serverInfo?.name !== "http-arena" ? `server ${JSON.stringify(answer.result?.serverInfo)}` : has(answer.result.instructions ?? "", "review_guide", "entry_rules");
});

await check("five tools, every one read only", async () => {
    const tools = (await rpc("tools/list", {})).result?.tools ?? [];
    const names = tools.map((t) => t.name).sort().join(",");
    if (names !== "entry_rules,profile,review_guide,rule,search_rules") return `tools ${names}`;
    return tools.every((t) => t.annotations?.readOnlyHint) ? null : "a tool that is not read only";
});

await check("review_guide is the reviewing page", async () => {
    const { error, text } = await call("review_guide", {});
    return error ?? has(text, "Reviewing an Entry", "/docs/add-framework/reviewing/", "Violation", "Reclassify");
});

await check("entry_rules binds a standard flagship to every entry, framework, standard and profile rules", async () => {
    const { error, text } = await call("entry_rules", { meta });
    return error ?? has(text, "all-entries#build-from-pinned-sources", "standard#use-framework-level-apis", "frameworks#completeness",
                        "### JSON TLS (`json-tls`)", "**Standard:**", "profile(\"static-h2\")", "`completeness` is missing");
});

await check("entry_rules leaves the tuned rules out of a standard entry", async () => {
    const { text } = await call("entry_rules", { meta });
    return text.includes("tuned#what-is-allowed") ? "tuned rules in it" : null;
});

await check("entry_rules finds what is wrong in meta.json", async () => {
    const bad = JSON.stringify({ display_name: "x", type: "production", mode: "fast", tests: ["baseline", "nope", "baseline"], colour: "red" });
    const { error, text } = await call("entry_rules", { meta: bad });
    return error ?? has(text, "`colour` is not a field", "\"production\", which is none of", "\"nope\", which is no profile", "more than once", "`language` is missing");
});

await check("entry_rules gives an engine the engine rules and no completeness", async () => {
    const engine = JSON.stringify({ display_name: "e", language: "C", engine: "epoll", type: "engine", description: "d", repo: "r", enabled: true,
                                    tests: ["json-tls"], maintainers: ["m"], completeness: { routing: false } });
    const { error, text } = await call("entry_rules", { meta: engine });
    return error ?? (text.includes("standard#use-framework-level-apis") ? "standard rules in it" : has(text, "engine#rules", "**Engine:**", "graded for framework entries only"));
});

await check("entry_rules holds an experimental entry to its mode, like every framework entry", async () => {
    const experimental = JSON.stringify({ display_name: "x", language: "Go", engine: "x", type: "experimental", mode: "standard", description: "d",
                                          repo: "r", enabled: true, tests: ["json-tls"], maintainers: ["m"], completeness: {} });
    const { error, text } = await call("entry_rules", { meta: experimental });
    if (error) return error;
    if (text.includes("**Engine")) return "an engine rule bound";
    return has(text, "standard#use-framework-level-apis", "frameworks#coverage", "**Standard:**");
});

await check("entry_rules holds a tuned entry to Standard's implementation and adds Tuned's configuration", async () => {
    const tuned = JSON.stringify({ display_name: "x", language: "Go", engine: "x", type: "flagship", mode: "tuned", description: "d",
                                   repo: "r", enabled: true, tests: ["json-tls"], maintainers: ["m"], completeness: {} });
    const { error, text } = await call("entry_rules", { meta: tuned });
    return error ?? has(text, "standard#use-framework-level-apis", "tuned#what-tuned-relaxes", "**Standard (binds a tuned entry's implementation too):**", "**Tuned (the configuration it may change):** The implementation is Standard's");
});

await check("entry_rules finds a framework entry missing scored profiles of a family it enters", async () => {
    const partial = JSON.stringify({ display_name: "x", language: "Go", engine: "x", type: "emerging", mode: "standard", description: "d",
                                     repo: "r", enabled: true, tests: ["baseline-h2"], maintainers: ["m"], completeness: { routing: false } });
    const { error, text } = await call("entry_rules", { meta: partial });
    return error ?? has(text, "enters the HTTP/2 family without static-h2, baseline-h2c, json-h2c", "says routing is not done");
});

await check("entry_rules gives the /spec route's rule to an entry whose spec lists h1", async () => {
    const withSpec = JSON.stringify({ display_name: "x", language: "Go", engine: "x", type: "emerging", mode: "tuned", description: "d",
                                      repo: "r", enabled: true, tests: ["echo-ws"], spec: ["h1"], maintainers: ["m"] });
    const { error, text } = await call("entry_rules", { meta: withSpec });
    if (error) return error;
    if (text.includes("`completeness` is missing")) return "asks a WebSocket-only entry for completeness";
    return has(text, "### Compliance (/spec) (`spec`)", "same listeners, parser and middleware as the benchmarked routes");
});

await check("profile and rule find the /spec route, and a profile by its link", async () => {
    const spec = await call("profile", { name: "spec" });
    const byLink = await call("rule", { id: "https://http-arena.com/docs/test-profiles/h1/json-tls/implementation/" });
    return spec.error ?? byLink.error ?? has(spec.text, "# Compliance (/spec) (`spec`)", "## Implementation guidelines") ?? has(byLink.text, "# JSON TLS (`json-tls`)");
});

await check("entry_rules refuses what is not JSON", async () => {
    const { error } = await call("entry_rules", { meta: "{ not json" });
    return error?.includes("not valid JSON") ? null : `answered ${error ?? "without an error"}`;
});

await check("profile answers the contract, the rules by type and the validation", async () => {
    const { error, text } = await call("profile", { name: "json-tls" });
    return error ?? has(text, "**Standard:**", "**Tuned:**", "**Engine:**", "## Implementation guidelines", "## Validation", "port 8081");
});

await check("profile names the profiles when it does not know one", async () => {
    const { error } = await call("profile", { name: "no-such-profile" });
    return error?.includes("json-tls") ? null : `answered ${error ?? "without an error"}`;
});

await check("rule answers one rule by id, and by its link", async () => {
    const byId = await call("rule", { id: "standard#use-framework-level-apis" });
    const byLink = await call("rule", { id: "https://http-arena.com/docs/add-framework/implementation-rules/frameworks/standard/#use-framework-level-apis" });
    return byId.error ?? byLink.error ?? has(byId.text + byLink.text, "## Use framework-level APIs") ?? (byId.text === byLink.text ? null : "the two differ");
});

await check("rule answers a whole page by its key", async () => {
    const { error, text } = await call("rule", { id: "all-entries" });
    return error ?? has(text, "all-entries#compute-every-response", "all-entries#treat-every-request-the-same");
});

await check("rule answers a profile's rule for one type", async () => {
    const { error, text } = await call("rule", { id: "json#tuned" });
    return error ?? has(text, "**Tuned:**");
});

await check("rule says it does not know an id", async () => {
    const { error } = await call("rule", { id: "no-such-rule" });
    return error?.includes("search_rules") ? null : `answered ${error ?? "without an error"}`;
});

await check("search_rules ranks the static cache rule first for its own words", async () => {
    const { error, text } = await call("search_rules", { query: "cache disk" });
    const first = text.split("\n").find((l) => l.startsWith("- `"));
    return error ?? (first?.includes("static-files#the-cache-is-the-server-s-own-and-follows-the-disk") ? null : `first hit ${first}`);
});

await check("search_rules finds the /spec route and matches words, not their insides", async () => {
    const spec = await call("search_rules", { query: "compliance strictly" });
    const word = await call("search_rules", { query: "spec" });
    const hits = word.text.split("\n").filter((l) => l.startsWith("- `")).map((l) => l.slice(3, l.indexOf("`", 3)));
    return spec.error ?? has(spec.text, "`spec`") ?? (hits.includes("baseline") ? "baseline matched on 'specific'" : null);
});

await check("rule answers a whole profile for a link to one of its sections, and a validation link", async () => {
    const section = await call("rule", { id: "https://http-arena.com/docs/test-profiles/gateway/gateway-h2/implementation/#cpu-allocation" });
    const validation = await call("rule", { id: "https://http-arena.com/docs/test-profiles/h1/json-tls/validation/" });
    return section.error ?? validation.error ?? has(section.text, "(`gateway-64`)", "**Standard:**") ?? has(validation.text, "(`json-tls`)");
});

await check("rule finds a section without the slash before its anchor, and refuses an empty id", async () => {
    const { error, text } = await call("rule", { id: "https://http-arena.com/docs/add-framework/implementation-rules/frameworks/standard#static-files" });
    const empty = await call("rule", { id: " " });
    return error ?? has(text, "## Static files") ?? (empty.error?.includes("Give a rule") ? null : `empty id answered ${empty.error ?? "without an error"}`);
});

await check("a new profile is not counted yet", async () => {
    const { error, text } = await call("profile", { name: "json" });
    return error ?? has(text, "none yet: it is new");
});

await check("entry_rules splits problems from what to check, lists reference pages, and binds the static rules only on a static profile", async () => {
    const plain = JSON.stringify({ display_name: "x", language: "Go", engine: "x", type: "emerging", mode: "standard", description: "d",
                                   repo: "https://github.com/someone/x", enabled: true, tests: ["echo-ws", "echo-ws-pipeline", "echo-ws-limited"], maintainers: ["someone"] });
    const { error, text } = await call("entry_rules", { meta: plain });
    if (error) return error;
    if (text.includes("static-files#the-cache-is-the-server-s-own")) return "static rules bound without a static profile";
    return has(text, "## To check", "The tier: the pull request gives public evidence", "who owns `repo`", "Reference, read with rule(id)", "- `meta-json#fields`: Fields");
});

await check("review_guide leaves out the part written for people setting an agent up", async () => {
    const { error, text } = await call("review_guide", {});
    return error ?? (text.includes("## With an agent") ? "the setup section is in it" : null);
});

await check("no tool answer holds the benchmark command", async () => {
    const answers = await Promise.all([call("review_guide", {}), call("entry_rules", { meta }), call("profile", { name: "unary-grpc" }), call("rule", { id: "meta-json" })]);
    const bad = answers.map((a) => a.text.match(/(?<![\w:/.])\/benchmark\b(?!\.)/)).filter(Boolean);
    return bad.length ? `found ${bad[0][0]}` : null;
});

process.exit(failed ? 1 : 0);
