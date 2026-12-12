// Writes a Brotli copy beside every text file of the laid-out site, as {name}.br: the lambda
// (site/lambda/Site.cs) sends it to a client that takes br, instead of compressing the file on
// every request at the server's fastest. Run by assemble_site.sh on the tree it laid out.
//
//   node scripts/precompress_site.mjs <site dir>
//
// Quality 11 with the largest window: data.js comes to about half of what the fastest makes. A
// file under 1 KB, or one Brotli does not make 10% smaller, gets no copy - the server compresses
// it as before. Fonts and pictures are compressed already. Node's zlib only, nothing to install.

import { brotliCompress, constants } from "node:zlib";
import { readdir, readFile, writeFile } from "node:fs/promises";
import { availableParallelism } from "node:os";
import { extname, join } from "node:path";
import { promisify } from "node:util";

const compress = promisify(brotliCompress);

const TEXT = new Set([".html", ".htm", ".css", ".js", ".mjs", ".json", ".svg", ".txt", ".xml", ".map", ".csv", ".webmanifest", ".md"]);

const MIN_SIZE = 1024;

const root = process.argv[2];

if (!root) {
    console.error("usage: node scripts/precompress_site.mjs <site dir>");
    process.exit(2);
}

const files = (await readdir(root, { recursive: true, withFileTypes: true }))
    .filter((entry) => entry.isFile() && TEXT.has(extname(entry.name).toLowerCase()))
    .map((entry) => join(entry.parentPath, entry.name));

let written = 0, before = 0, after = 0;

async function precompress(file) {
    const content = await readFile(file);

    if (content.length < MIN_SIZE) {
        return;
    }

    const compressed = await compress(content, {
        params: {
            [constants.BROTLI_PARAM_QUALITY]: constants.BROTLI_MAX_QUALITY,
            [constants.BROTLI_PARAM_LGWIN]: constants.BROTLI_MAX_WINDOW_BITS,
            [constants.BROTLI_PARAM_SIZE_HINT]: content.length,
        },
    });

    if (compressed.length > content.length * 0.9) {
        return;
    }

    await writeFile(file + ".br", compressed);

    written++;
    before += content.length;
    after += compressed.length;
}

// zlib compresses on libuv's thread pool, so a few at once use the cores
let next = 0;

await Promise.all(Array.from({ length: availableParallelism() }, async () => {
    while (next < files.length) {
        await precompress(files[next++]);
    }
}));

console.log(`precompress_site: ${written} of ${files.length} text files with a .br beside them, ${(before / 1e6).toFixed(1)} MB as ${(after / 1e6).toFixed(1)} MB`);
