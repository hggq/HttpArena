'use strict';

// The json profile's change to the document: every array in it, at every
// depth, reversed and then rotated right by k places (k modulo its length).
// With k = 1, [a, b, c, d] becomes [a, d, c, b]. Objects keep their members.
function reorder(v, k) {
    if (Array.isArray(v)) {
        const n = v.length;
        const r = n ? k % n : 0;
        const out = new Array(n);
        for (let j = 0; j < n; j++) {
            // reversed, then its last r moved to the front
            out[j] = reorder(v[n - 1 - (j < r ? n - r + j : j - r)], k);
        }
        return out;
    }
    if (v !== null && typeof v === 'object') {
        for (const key of Object.keys(v)) v[key] = reorder(v[key], k);
    }
    return v;
}

// express.json() reads an empty body as {}, and a body that is only a byte
// order mark too, since its decoder drops the mark first. Neither is JSON, so
// both are refused before they get there.
function notEmpty(req, res, buf) {
    const onlyBom = buf.length === 3 && buf[0] === 0xef && buf[1] === 0xbb && buf[2] === 0xbf;
    if (buf.length === 0 || onlyBom) {
        const err = new Error('the body is empty, not a JSON document');
        err.status = 400;
        throw err;
    }
}

module.exports = { reorder, notEmpty };
