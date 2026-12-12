// Read-only checks against an address: node tests/smoke.mjs https://http-arena.com/

const base = new URL(process.argv[2] ?? "http://localhost:8080/");

let failed = 0;

async function check(name, path, expect, headers = {}) {
    try {
        const response = await fetch(new URL(path, base), { redirect: "manual", headers });
        const body = await response.text();
        const problem = expect(response, body);
        console.log(`${problem ? "FAIL" : "ok  "} ${name}${problem ? `: ${problem}` : ""}`);
        if (problem) failed++;
    } catch (e) {
        console.log(`FAIL ${name}: ${e.message}`);
        failed++;
    }
}

const status = (code) => (r) => r.status === code ? null : `answered ${r.status}`;

await check("the board", "./", (r, body) => r.status !== 200 ? `answered ${r.status}` : body.includes("HttpArena") ? null : "no HttpArena in it");
await check("the site is published", "api/site", (r, body) => r.status !== 200 ? `answered ${r.status}` : JSON.parse(body).commit ? null : "no commit");
await check("a folder answers with its index", "docs/", status(200));
await check("a folder without its slash is sent on", "docs", (r) => r.status !== 301 ? `answered ${r.status}` : r.headers.get("location") === "docs/" ? null : `sent to ${r.headers.get("location")}`);
await check("a path that is nothing is 404", "no/such/page/", status(404));
await check("any origin may read the site", "openapi.json", (r) => r.status !== 200 ? `answered ${r.status}` : r.headers.get("access-control-allow-origin") === "*" ? null : "no Access-Control-Allow-Origin: *");
await check("pages are asked for again each time", "./", (r) => r.status !== 200 ? `answered ${r.status}` : r.headers.get("cache-control") === "no-cache" ? null : `Cache-Control: ${r.headers.get("cache-control")}`);
await check("the results are asked for again each time", "data.js", (r) => r.status !== 200 ? `answered ${r.status}` : r.headers.get("cache-control") === "no-cache" ? null : `Cache-Control: ${r.headers.get("cache-control")}`);
await check("fonts are kept for a year", "assets/sr/fonts/inter.woff2", (r) => r.status !== 200 ? `answered ${r.status}` : r.headers.get("cache-control") === "public, max-age=31536000" ? null : `Cache-Control: ${r.headers.get("cache-control")}`);

// uncompressed, so that a compressed copy made meanwhile does not change the ETag between the two
const identity = { "Accept-Encoding": "identity" };
const eTag = await fetch(new URL("./", base), { headers: identity }).then(async (r) => (await r.arrayBuffer(), r.headers.get("etag"))).catch(() => null);
await check("an unchanged page is not sent again", "./", status(304), { ...identity, "If-None-Match": eTag ?? "none" });

await check("badges for shields.io", "badge/index.json", (r, body) => r.status !== 200 ? `answered ${r.status}` : JSON.parse(body) && null);
await check("the entries", "api/frameworks", (r, body) => r.status !== 200 ? `answered ${r.status}` : typeof JSON.parse(body) === "object" ? null : "not an object");
await check("the publishes", "api/publishes", (r, body) => r.status !== 200 ? `answered ${r.status}` : Array.isArray(JSON.parse(body)) ? null : "not a list");
await check("a log is sent on to the repository", "logs/baseline/4096/actix.log", (r) => r.status !== 302 ? `answered ${r.status}` : r.headers.get("location") === "https://raw.githubusercontent.com/MDA2AV/HttpArena/main/site/static/logs/baseline/4096/actix.log" ? null : `sent to ${r.headers.get("location")}`);
await check("ingest wants a key", "api/ingest/site", status(401));

// one entry's results, when anything was published yet
const results = await fetch(new URL("api/results", base)).then((r) => r.json()).catch(() => ({}));
const slug = Object.keys(results)[0];
if (slug) {
    await check(`results of ${slug}`, `api/results/${slug}`, (r, body) => {
        const file = JSON.parse(body);
        return file.framework && file.results ? null : "no framework or results";
    });
}

process.exit(failed ? 1 : 0);
