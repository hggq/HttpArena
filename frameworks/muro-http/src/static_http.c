/* static_http.c: HTTP details of the /static handler: path decoding and
   checks, content types, Accept-Encoding negotiation and conditional
   request headers.
   Copied unchanged from examples/static/static_http.c in murolang/muro-http at
   commit 68ad3e3bb1e0caa45984c421cd451f1706fd7ced (MIT License,
   Copyright (c) 2026 Murolang; see LICENSE in this folder). It targets
   the C host API of muro-http at that commit. */
#line 1
#include "static_http.h"

#include <stdio.h>
#include <string.h>

static int hex_val(int c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

int static_pct_decode(const uint8_t *in, size_t n, uint8_t *out, size_t cap, size_t *out_n) {
  size_t i = 0;
  size_t o = 0;
  if (out_n) *out_n = 0;
  if (!in && n) return -1;
  if (!out && cap) return -1;
  while (i < n) {
    uint8_t c = in[i];
    if (c == 0) return -1;
    if (c == '%') {
      int h, l;
      if (i + 2 >= n) return -1;
      h = hex_val(in[i + 1]);
      l = hex_val(in[i + 2]);
      if (h < 0 || l < 0) return -1;
      c = (uint8_t)((h << 4) | l);
      if (c == 0) return -1;
      i += 3;
    } else {
      i += 1;
    }
    if (o >= cap) return -1;
    out[o++] = c;
  }
  if (out_n) *out_n = o;
  return 0;
}

static int ends_with(const char *s, size_t n, const char *suf) {
  size_t m = strlen(suf);
  if (n < m) return 0;
  return memcmp(s + n - m, suf, m) == 0;
}

int static_is_precompressed_name(const char *rel) {
  const char *base;
  size_t n;
  if (!rel) return 0;
  base = strrchr(rel, '/');
  base = base ? base + 1 : rel;
  n = strlen(base);
  return ends_with(base, n, ".br") || ends_with(base, n, ".gz");
}

int static_safe_rel(const uint8_t *path, size_t n, char *out, size_t cap) {
  static const char prefix[] = "/static/";
  uint8_t dec[4096];
  size_t dec_n = 0;
  size_t i = 0;
  int any = 0;
  if (!out || cap == 0) return 400;
  out[0] = 0;
  if (!path || n == 0) return 404;
  if (n > 8192) return 400;
  for (i = 0; i < n; i++) {
    if (path[i] == 0) return 400;
  }
  if (n < sizeof prefix - 1 || memcmp(path, prefix, sizeof prefix - 1) != 0) return 404;
  path += sizeof prefix - 1;
  n -= sizeof prefix - 1;
  if (n == 0) return 404;
  i = 0;
  while (i < n) {
    size_t start = i;
    size_t seg_n;
    uint8_t seg[256];
    size_t sn = 0;
    while (i < n && path[i] != '/') i++;
    seg_n = i - start;
    if (seg_n == 0) return 404;
    if (static_pct_decode(path + start, seg_n, seg, sizeof seg, &sn) < 0) return 400;
    if (sn == 0 || sn > 255) return sn == 0 ? 404 : 400;
    if (sn == 1 && seg[0] == '.') return 404;
    if (sn == 2 && seg[0] == '.' && seg[1] == '.') return 404;
    if (seg[0] == '.') return 404;
    {
      size_t k;
      for (k = 0; k < sn; k++) {
        if (seg[k] == '/' || seg[k] == '\\' || seg[k] == 0) return 404;
      }
    }
    if (any) {
      if (dec_n + 1 >= sizeof dec) return 400;
      dec[dec_n++] = '/';
    }
    if (dec_n + sn >= sizeof dec) return 400;
    memcpy(dec + dec_n, seg, sn);
    dec_n += sn;
    any = 1;
    if (i < n && path[i] == '/') i++;
  }
  if (!any || dec_n == 0) return 404;
  dec[dec_n] = 0;
  if (static_is_precompressed_name((const char *)dec)) return 404;
  if (dec_n + 1 > cap) return 400;
  memcpy(out, dec, dec_n + 1);
  return 0;
}

static int token_eq(const uint8_t *p, size_t n, const char *lit) {
  size_t i;
  size_t m = strlen(lit);
  if (n != m) return 0;
  for (i = 0; i < n; i++) {
    unsigned char c = p[i];
    if (c >= 'A' && c <= 'Z') c = (unsigned char)(c - 'A' + 'a');
    if (c != (unsigned char)lit[i]) return 0;
  }
  return 1;
}

static const uint8_t *skip_ows(const uint8_t *p, const uint8_t *end) {
  while (p < end && (*p == ' ' || *p == '\t')) p++;
  return p;
}

static const uint8_t *rskip_ows(const uint8_t *start, const uint8_t *end) {
  while (end > start && (end[-1] == ' ' || end[-1] == '\t')) end--;
  return end;
}

/* qvalue: 0[.0-3 digits] or 1[.000]. Returns 0..1000, or -1. */
static int parse_qvalue(const uint8_t *p, const uint8_t *end, const uint8_t **next) {
  int q;
  int digits = 0;
  int frac = 0;
  if (p >= end || (*p != '0' && *p != '1')) return -1;
  q = (*p == '1') ? 1000 : 0;
  p++;
  if (p < end && *p == '.') {
    p++;
    while (p < end && *p >= '0' && *p <= '9') {
      if (digits >= 3) return -1;
      frac = frac * 10 + (*p - '0');
      digits++;
      p++;
    }
    if (digits == 0) return -1;
    while (digits < 3) {
      frac *= 10;
      digits++;
    }
    if (q == 1000) {
      if (frac != 0) return -1;
    } else {
      q = frac;
    }
  }
  *next = p;
  return q;
}

static int apply_coding(const uint8_t *name, size_t n, int q, int *br_q, int *gzip_q, int *identity_q,
                        int *star_q) {
  int *slot = NULL;
  if (token_eq(name, n, "br")) slot = br_q;
  else if (token_eq(name, n, "gzip")) slot = gzip_q;
  else if (token_eq(name, n, "identity")) slot = identity_q;
  else if (n == 1 && name[0] == '*') slot = star_q;
  else return 0;
  *slot = q;
  return 0;
}

int static_parse_accept_encoding(const uint8_t *s, size_t n, int *br_q, int *gzip_q, int *identity_q,
                                int *star_q) {
  const uint8_t *p;
  const uint8_t *end;
  if (!br_q || !gzip_q || !identity_q || !star_q) return -1;
  *br_q = -1;
  *gzip_q = -1;
  *identity_q = -1;
  *star_q = -1;
  if (!s || n == 0) return 0;
  p = s;
  end = s + n;
  while (p < end) {
    const uint8_t *ns;
    const uint8_t *ne;
    const uint8_t *comma;
    int q = 1000;
    p = skip_ows(p, end);
    if (p >= end) break;
    comma = p;
    while (comma < end && *comma != ',') comma++;
    ne = rskip_ows(p, comma);
    if (ne == p) return -1;
    ns = p;
    while (p < ne && *p != ';') p++;
    if (p == ns) return -1;
    {
      const uint8_t *name_end = rskip_ows(ns, p);
      size_t name_n;
      const uint8_t *qnext;
      if (name_end == ns) return -1;
      name_n = (size_t)(name_end - ns);
      if (p < ne && *p == ';') {
        const uint8_t *qp;
        p = skip_ows(p + 1, ne);
        if (p + 2 > ne || (p[0] != 'q' && p[0] != 'Q') || p[1] != '=') return -1;
        qp = p + 2;
        q = parse_qvalue(qp, ne, &qnext);
        if (q < 0) return -1;
        qnext = skip_ows(qnext, ne);
        if (qnext != ne) return -1;
      }
      if (apply_coding(ns, name_n, q, br_q, gzip_q, identity_q, star_q) < 0) return -1;
    }
    p = comma < end ? comma + 1 : end;
  }
  return 0;
}

/* listed is the explicit q, or -1 if unlisted. star is the q for `*`,
   or -1 if `*` is unlisted. implicit is the RFC 9110 default when
   both are unlisted: 1000 for identity, -1 (not acceptable) for
   br and gzip. */
static int eff_q(int listed, int star, int implicit) {
  if (listed >= 0) return listed;
  if (star >= 0) return star;
  return implicit;
}

int static_choose_coding(int header_present, int br_q, int gzip_q, int identity_q, int star_q,
                         int have_br, int have_gzip) {
  int qb = -1;
  int qg = -1;
  int qi;
  if (!header_present) return ST_CODING_IDENTITY;
  if (have_br) qb = eff_q(br_q, star_q, -1);
  if (have_gzip) qg = eff_q(gzip_q, star_q, -1);
  qi = eff_q(identity_q, star_q, 1000);
  /* Highest q among those above 0 wins. A tie prefers br, then
     gzip, then the original. */
  if (qb > 0 && qb >= qg && qb >= qi) return ST_CODING_BR;
  if (qg > 0 && qg >= qi) return ST_CODING_GZIP;
  if (qi > 0) return ST_CODING_IDENTITY;
  return ST_CODING_NONE;
}

static int parse_u64(const uint8_t *p, const uint8_t *end, uint64_t *out, const uint8_t **next) {
  uint64_t v = 0;
  if (p >= end || *p < '0' || *p > '9') return -1;
  while (p < end && *p >= '0' && *p <= '9') {
    uint64_t d = (uint64_t)(*p - '0');
    if (v > (UINT64_MAX - d) / 10) return -1;
    v = v * 10 + d;
    p++;
  }
  *out = v;
  *next = p;
  return 0;
}

int static_parse_range(const uint8_t *s, size_t n, uint64_t len, uint64_t *start, uint64_t *end) {
  const uint8_t *p;
  const uint8_t *e;
  const uint8_t *next;
  uint64_t a = 0;
  uint64_t b = 0;
  int has_a = 0;
  int has_b = 0;
  if (!start || !end) return 0;
  if (!s || n == 0) return 0;
  p = skip_ows(s, s + n);
  e = rskip_ows(p, s + n);
  if ((size_t)(e - p) < 6) return 0;
  if (!token_eq(p, 5, "bytes") || p[5] != '=') return 0;
  p += 6;
  p = skip_ows(p, e);
  if (p < e && *p != '-') {
    if (parse_u64(p, e, &a, &next) < 0) return 0;
    p = next;
    has_a = 1;
  }
  if (p >= e || *p != '-') return 0;
  p++;
  if (p < e) {
    if (parse_u64(p, e, &b, &next) < 0) return 0;
    p = next;
    has_b = 1;
  }
  p = skip_ows(p, e);
  if (p != e) {
    if (p < e && *p == ',') return 0;
    return 0;
  }
  if (!has_a && !has_b) return 0;
  if (len == 0) return 2;
  if (!has_a) {
    if (b == 0) return 2;
    if (b >= len) {
      *start = 0;
      *end = len - 1;
    } else {
      *start = len - b;
      *end = len - 1;
    }
    return 1;
  }
  if (a >= len) return 2;
  if (!has_b) {
    *start = a;
    *end = len - 1;
    return 1;
  }
  if (b < a) return 0;
  if (b >= len) b = len - 1;
  *start = a;
  *end = b;
  return 1;
}

static int mon_index(const uint8_t *p) {
  static const char *mons = "JanFebMarAprMayJunJulAugSepOctNovDec";
  int i;
  for (i = 0; i < 12; i++) {
    if (memcmp(p, mons + i * 3, 3) == 0) return i;
  }
  return -1;
}

static int wday_index(const uint8_t *p, size_t n) {
  static const char *days[] = {"Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"};
  static const char *sh[] = {"Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"};
  int i;
  for (i = 0; i < 7; i++) {
    if (n == 3 && memcmp(p, sh[i], 3) == 0) return i;
    if (n == strlen(days[i]) && memcmp(p, days[i], n) == 0) return i;
  }
  return -1;
}

static int two(const uint8_t *p, int *out) {
  if (p[0] < '0' || p[0] > '9' || p[1] < '0' || p[1] > '9') return -1;
  *out = (p[0] - '0') * 10 + (p[1] - '0');
  return 0;
}

static int parse_hms(const uint8_t *p, int *hh, int *mm, int *ss) {
  if (p[2] != ':' || p[5] != ':') return -1;
  if (two(p, hh) < 0 || two(p + 3, mm) < 0 || two(p + 6, ss) < 0) return -1;
  if (*hh > 23 || *mm > 59 || *ss > 60) return -1;
  return 0;
}

static int finish_date(int wday, int year, int mon, int day, int hh, int mm, int ss, time_t *out) {
  struct tm tm;
  struct tm got;
  time_t t;
  if (year < 1970 || mon < 0 || mon > 11 || day < 1 || day > 31) return -1;
  memset(&tm, 0, sizeof tm);
  tm.tm_year = year - 1900;
  tm.tm_mon = mon;
  tm.tm_mday = day;
  tm.tm_hour = hh;
  tm.tm_min = mm;
  tm.tm_sec = ss;
  tm.tm_isdst = 0;
  t = timegm(&tm);
  if (t == (time_t)-1) return -1;
  if (!gmtime_r(&t, &got)) return -1;
  if (got.tm_year != tm.tm_year || got.tm_mon != tm.tm_mon || got.tm_mday != tm.tm_mday) return -1;
  if (got.tm_wday != wday) return -1;
  *out = t;
  return 0;
}

int static_http_date_parse(const uint8_t *s, size_t n, time_t *out) {
  int wday, day, mon, year, hh, mm, ss;
  if (!s || !out) return -1;
  if (n == 29 && s[3] == ',' && s[4] == ' ' && s[7] == ' ' && s[11] == ' ' && s[16] == ' ' &&
      s[19] == ':' && s[22] == ':' && memcmp(s + 25, " GMT", 4) == 0) {
    wday = wday_index(s, 3);
    if (wday < 0 || two(s + 5, &day) < 0) return -1;
    mon = mon_index(s + 8);
    if (mon < 0) return -1;
    if (s[12] < '0' || s[12] > '9' || s[13] < '0' || s[13] > '9' || s[14] < '0' || s[14] > '9' ||
        s[15] < '0' || s[15] > '9')
      return -1;
    year = (s[12] - '0') * 1000 + (s[13] - '0') * 100 + (s[14] - '0') * 10 + (s[15] - '0');
    if (parse_hms(s + 17, &hh, &mm, &ss) < 0) return -1;
    return finish_date(wday, year, mon, day, hh, mm, ss, out);
  }
  if (n >= 24 && s[n - 4] == ' ' && memcmp(s + n - 3, "GMT", 3) == 0) {
    const uint8_t *comma = memchr(s, ',', n);
    size_t wn;
    int y2;
    if (!comma || comma < s + 6) return -1;
    wn = (size_t)(comma - s);
    wday = wday_index(s, wn);
    if (wday < 0 || comma[1] != ' ') return -1;
    if ((size_t)(s + n - (comma + 2)) < 20) return -1;
    if (two(comma + 2, &day) < 0 || comma[4] != '-') return -1;
    mon = mon_index(comma + 5);
    if (mon < 0 || comma[8] != '-') return -1;
    if (two(comma + 9, &y2) < 0 || comma[11] != ' ') return -1;
    year = y2 >= 50 ? 1900 + y2 : 2000 + y2;
    if (parse_hms(comma + 12, &hh, &mm, &ss) < 0) return -1;
    if (comma + 20 + 4 != s + n) return -1;
    return finish_date(wday, year, mon, day, hh, mm, ss, out);
  }
  if (n == 24 && s[3] == ' ' && s[7] == ' ' && s[10] == ' ' && s[19] == ' ') {
    wday = wday_index(s, 3);
    mon = mon_index(s + 4);
    if (wday < 0 || mon < 0) return -1;
    if (s[8] == ' ') day = s[9] - '0';
    else if (two(s + 8, &day) < 0) return -1;
    if (s[8] != ' ' && (s[8] < '0' || s[8] > '9')) return -1;
    if (day < 1 || day > 31) return -1;
    if (parse_hms(s + 11, &hh, &mm, &ss) < 0) return -1;
    if (s[20] < '0' || s[21] < '0' || s[22] < '0' || s[23] < '0') return -1;
    year = (s[20] - '0') * 1000 + (s[21] - '0') * 100 + (s[22] - '0') * 10 + (s[23] - '0');
    return finish_date(wday, year, mon, day, hh, mm, ss, out);
  }
  return -1;
}

int static_http_date_format(time_t sec, char out[30]) {
  static const char *wday[] = {"Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"};
  static const char *mon[] = {"Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"};
  struct tm tm;
  int n;
  if (!out || gmtime_r(&sec, &tm) == NULL) return -1;
  if (tm.tm_wday < 0 || tm.tm_wday > 6 || tm.tm_mon < 0 || tm.tm_mon > 11) return -1;
  n = snprintf(out, 30, "%s, %02d %s %04d %02d:%02d:%02d GMT", wday[tm.tm_wday], tm.tm_mday, mon[tm.tm_mon],
               tm.tm_year + 1900, tm.tm_hour, tm.tm_min, tm.tm_sec);
  if (n != 29) return -1;
  return 0;
}

static uint64_t mix64(uint64_t x) {
  x ^= x >> 30;
  x *= 0xbf58476d1ce4e5b9ULL;
  x ^= x >> 27;
  x *= 0x94d049bb133111ebULL;
  x ^= x >> 31;
  return x;
}

int static_etag_format(uint64_t dev, uint64_t ino, uint64_t size, uint64_t mtime_ns, int enc, char *out,
                       size_t cap) {
  uint64_t id = mix64(dev + 0x9e3779b97f4a7c15ULL) ^ mix64(ino);
  const char *suf = "";
  int n;
  if (!out || cap == 0) return -1;
  if (enc == ST_CODING_BR) suf = "-br";
  else if (enc == ST_CODING_GZIP) suf = "-gz";
  n = snprintf(out, cap, "\"%016llx-%llx-%016llx%s\"", (unsigned long long)id, (unsigned long long)size,
               (unsigned long long)mtime_ns, suf);
  if (n < 0 || (size_t)n >= cap) return -1;
  return n;
}

static int tag_eq(const uint8_t *p, size_t n, const char *etag, int weak_cmp, int weak) {
  size_t m;
  if (!etag) return 0;
  m = strlen(etag);
  if (!weak_cmp && weak) return 0;
  if (n != m || memcmp(p, etag, m) != 0) return 0;
  return 1;
}

int static_etag_match(const uint8_t *s, size_t n, const char *etag, int weak_cmp, int *star, int *valid) {
  const uint8_t *p;
  const uint8_t *end;
  int matched = 0;
  int saw = 0;
  int saw_star = 0;
  if (star) *star = 0;
  if (valid) *valid = 0;
  if (!s) return 0;
  p = s;
  end = s + n;
  while (p < end) {
    int weak = 0;
    const uint8_t *comma;
    const uint8_t *te;
    p = skip_ows(p, end);
    if (p >= end) break;
    comma = p;
    while (comma < end && *comma != ',') comma++;
    te = rskip_ows(p, comma);
    if (te == p) return 0;
    saw = 1;
    if (te - p == 1 && p[0] == '*') {
      saw_star = 1;
    } else {
      const uint8_t *q;
      if ((te - p) >= 2 && (p[0] == 'W' || p[0] == 'w') && p[1] == '/') {
        weak = 1;
        p += 2;
        p = skip_ows(p, te);
      }
      if (p >= te || *p != '"') return 0;
      q = p + 1;
      while (q < te && *q != '"') {
        if (*q < 0x21 || *q == 0x7f) return 0;
        q++;
      }
      if (q >= te || *q != '"' || q + 1 != te) return 0;
      if (tag_eq(p, (size_t)(q + 1 - p), etag, weak_cmp, weak)) matched = 1;
    }
    p = comma < end ? comma + 1 : end;
  }
  if (!saw) return 0;
  if (saw_star && (matched || n > 1)) {
    const uint8_t *t = skip_ows(s, end);
    const uint8_t *u = rskip_ows(t, end);
    if (!(u - t == 1 && t[0] == '*')) return 0;
  }
  if (valid) *valid = 1;
  if (saw_star) {
    if (star) *star = 1;
    return 0;
  }
  return matched;
}

static int ext_eq(const char *ext, size_t n, const char *lit) {
  size_t i;
  size_t m = strlen(lit);
  if (n != m) return 0;
  for (i = 0; i < n; i++) {
    unsigned char c = (unsigned char)ext[i];
    if (c >= 'A' && c <= 'Z') c = (unsigned char)(c - 'A' + 'a');
    if (c != (unsigned char)lit[i]) return 0;
  }
  return 1;
}

const char *static_content_type(const char *rel) {
  const char *base;
  const char *dot;
  size_t n;
  if (!rel) return "application/octet-stream";
  base = strrchr(rel, '/');
  base = base ? base + 1 : rel;
  dot = strrchr(base, '.');
  if (!dot || dot == base || dot[1] == 0) return "application/octet-stream";
  dot++;
  n = strlen(dot);
  if (ext_eq(dot, n, "css")) return "text/css";
  if (ext_eq(dot, n, "js")) return "text/javascript";
  if (ext_eq(dot, n, "html") || ext_eq(dot, n, "htm")) return "text/html; charset=utf-8";
  if (ext_eq(dot, n, "json")) return "application/json";
  if (ext_eq(dot, n, "svg")) return "image/svg+xml";
  if (ext_eq(dot, n, "webp")) return "image/webp";
  if (ext_eq(dot, n, "woff2")) return "font/woff2";
  if (ext_eq(dot, n, "png")) return "image/png";
  if (ext_eq(dot, n, "jpg") || ext_eq(dot, n, "jpeg")) return "image/jpeg";
  if (ext_eq(dot, n, "gif")) return "image/gif";
  if (ext_eq(dot, n, "ico")) return "image/x-icon";
  if (ext_eq(dot, n, "txt")) return "text/plain; charset=utf-8";
  if (ext_eq(dot, n, "xml")) return "application/xml";
  if (ext_eq(dot, n, "woff")) return "font/woff";
  if (ext_eq(dot, n, "map")) return "application/json";
  if (ext_eq(dot, n, "wasm")) return "application/wasm";
  if (ext_eq(dot, n, "pdf")) return "application/pdf";
  return "application/octet-stream";
}
