/* static_http.h: interface of the HTTP details of the /static handler
   (static_http.c).
   Copied unchanged from examples/static/static_http.h in murolang/muro-http at
   commit 68ad3e3bb1e0caa45984c421cd451f1706fd7ced (MIT License,
   Copyright (c) 2026 Murolang; see LICENSE in this folder). It targets
   the C host API of muro-http at that commit. */
#line 1
#ifndef STATIC_HTTP_H
#define STATIC_HTTP_H

#include <stddef.h>
#include <stdint.h>
#include <time.h>

/* Relative path under the static root. 0 ok. 400 is a malformed
   percent-encoding or a NUL. 404 is anything that is not one safe
   file name under /static/. out is NUL-terminated. A result that
   does not fit is 400 and out is left untouched. */
int static_safe_rel(const uint8_t *path, size_t n, char *out, size_t cap);

/* One RFC 3986 percent-decode. 0 ok, -1 malformed, including %00.
   out_n is set only on success. The output is not NUL-terminated. */
int static_pct_decode(const uint8_t *in, size_t n, uint8_t *out, size_t cap, size_t *out_n);

/* q is -1 when that coding is not listed, otherwise 0..1000.
   0 the field parsed. -1 it is malformed and should be ignored. */
int static_parse_accept_encoding(const uint8_t *s, size_t n, int *br_q, int *gzip_q,
                                int *identity_q, int *star_q);

#define ST_CODING_IDENTITY 0
#define ST_CODING_GZIP 1
#define ST_CODING_BR 2
#define ST_CODING_NONE 3

/* header_present 0 is "no Accept-Encoding": identity.
   have_br and have_gzip are 1 when that sibling is a regular file.
   When a header is present, unlisted identity has implicit q=1
   unless `*` supplies a q (RFC 9110). The highest q among br,
   gzip, and identity wins. A tie prefers br, then gzip, then
   identity. ST_CODING_NONE means no acceptable representation
   (406). */
int static_choose_coding(int header_present, int br_q, int gzip_q, int identity_q, int star_q,
                         int have_br, int have_gzip);

/* 0 the Range header is ignored (missing, malformed, another unit,
   or more than one range). 1 satisfiable, *start and *end inclusive.
   2 unsatisfiable. len is the identity representation length.
   A zero-length representation is unsatisfiable for every range. */
int static_parse_range(const uint8_t *s, size_t n, uint64_t len, uint64_t *start, uint64_t *end);

/* 0 ok, -1 not an HTTP-date. IMF-fixdate, rfc850, and asctime. */
int static_http_date_parse(const uint8_t *s, size_t n, time_t *out);

/* IMF-fixdate, 29 bytes and a NUL. 0 ok, -1 if the clock value
   cannot be formatted. */
int static_http_date_format(time_t sec, char out[30]);

/* Strong ETag, quotes included. enc is a ST_CODING_* value.
   The first field mixes dev and ino. It is not the raw inode.
   Returns the length without the NUL, or -1 if it does not fit. */
int static_etag_format(uint64_t dev, uint64_t ino, uint64_t size, uint64_t mtime_ns, int enc,
                       char *out, size_t cap);

/* 1 when a listed tag matches etag (quotes included).
   weak_cmp 1 is the weak comparison function.
   *star is 1 when the field is a lone "*".
   *valid is 0 when the field is malformed; the caller ignores it. */
int static_etag_match(const uint8_t *s, size_t n, const char *etag, int weak_cmp, int *star,
                      int *valid);

/* Content-Type for the file name. Never NULL. */
const char *static_content_type(const char *rel);

/* 1 when the final segment ends in ".br" or ".gz". */
int static_is_precompressed_name(const char *rel);

#endif
