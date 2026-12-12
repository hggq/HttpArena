// Command uio-http1 is the HttpArena standard entry for uhttp, uio's pure-async
// HTTP/1.1 server. Connections are uio's; each connection's turn parses
// requests with zero-copy head views (batching consecutive bodyless keep-alive
// pipelined requests) and dispatches handlers on uio's elastic shardpool
// executor without a goroutine per connection.
package main

import (
	"bytes"
	"context"
	"crypto/tls"
	"encoding/json"
	"errors"
	"io"
	"log"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/redis/go-redis/v9"
	"github.com/urpc/uio"
	"github.com/urpc/uio/uhttp"
	"github.com/urpc/uio/uhttp/middleware"
	"github.com/urpc/uio/utls"
)

type Rating struct {
	Score int `json:"score"`
	Count int `json:"count"`
}

type DatasetItem struct {
	ID       int      `json:"id"`
	Name     string   `json:"name"`
	Category string   `json:"category"`
	Price    int      `json:"price"`
	Quantity int      `json:"quantity"`
	Active   bool     `json:"active"`
	Tags     []string `json:"tags"`
	Rating   Rating   `json:"rating"`
}

type ProcessedItem struct {
	DatasetItem
	Total int `json:"total"`
}

type ProcessResponse struct {
	Items []ProcessedItem `json:"items"`
	Count int             `json:"count"`
}

var dataset []DatasetItem

func loadDataset() {
	path := os.Getenv("DATASET_PATH")
	if path == "" {
		path = "/data/dataset.json"
	}
	data, err := os.ReadFile(path)
	if err != nil {
		return
	}
	if err := json.Unmarshal(data, &dataset); err != nil {
		log.Printf("dataset %s: %v", path, err)
	}
}

func newHandler() *uhttp.ServeMux {
	mux := uhttp.NewServeMux()

	compressJSON := middleware.CompressWith(middleware.CompressConfig{
		MinSize: -1,
	})

	mux.HandleFunc("GET /baseline11", baseline11)
	mux.HandleFunc("POST /baseline11", baseline11)
	mux.HandleFunc("GET /baseline2", baseline11)
	mux.HandleFunc("POST /baseline2", baseline11)
	mux.HandleFunc("GET /pipeline", pipeline)
	mux.HandleFunc("POST /echo", echoBody)
	mux.HandleFunc("GET /delay/{ms}", delay)
	mux.Handle("GET /json/{count}", compressJSON(uhttp.HandlerFunc(jsonItems)))
	mux.HandleFunc("GET /static/{name}", staticFile)
	mux.HandleFunc("GET /async-db", asyncDb)
	mux.HandleFunc("GET /fortunes", fortunes)
	mux.HandleFunc("GET /crud/items", crudList)
	mux.HandleFunc("POST /crud/items", crudCreate)
	mux.HandleFunc("GET /crud/items/{id}", crudRead)
	mux.HandleFunc("PUT /crud/items/{id}", crudUpdate)
	mux.HandleFunc("GET /spec", specGet)
	mux.HandleFunc("POST /spec", specPost)
	mux.HandleFunc("OPTIONS /spec", specOptions)
	mux.HandleFunc("GET /spec/headers", specHeaders)
	mux.HandleFunc("POST /spec/headers", specHeaders)

	// RFC 9112 §3.2.4 asterisk-form ("OPTIONS *") is not an origin-form path;
	// ServeMux skips path canonicalization for it and delegates to NotFound.
	mux.NotFound = uhttp.HandlerFunc(func(w uhttp.ResponseWriter, r *uhttp.Request) {
		if r.Method == uhttp.MethodOptions && string(r.URI.Path) == "*" {
			specOptions(w, r)
			return
		}
		w.WriteHeader(uhttp.StatusNotFound)
	})

	return mux
}

// ---------- baseline, pipeline, echo, delay ----------

var bodyBufs = sync.Pool{New: func() any {
	b := make([]byte, 0, 512)
	return &b
}}

func readAllInto(b []byte, r io.Reader) ([]byte, error) {
	for {
		if len(b) == cap(b) {
			b = append(b, 0)[:len(b)]
		}
		n, err := r.Read(b[len(b):cap(b)])
		b = b[:len(b)+n]
		if err != nil {
			if err == io.EOF {
				return b, nil
			}
			return b, err
		}
	}
}

func atoiQuery(r *uhttp.Request, key string) int {
	v := r.QueryValue(key)
	if v == "" {
		return 0
	}
	n, err := strconv.Atoi(v)
	if err != nil {
		return 0
	}
	return n
}

var smallLenStr = [...]string{
	"0", "1", "2", "3", "4", "5", "6", "7", "8", "9",
	"10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20",
}

var sumBufPool = sync.Pool{New: func() any { return new([24]byte) }}

func writeSum(w uhttp.ResponseWriter, sum int, head bool) {
	h := w.Header()
	h.Set("Content-Type", "text/plain")
	if sum >= 0 && sum < 100 {
		s := strconv.Itoa(sum)
		if head {
			h.Set("Content-Length", smallLenStr[len(s)])
		}
		_, _ = w.WriteString(s)
		return
	}
	bp := sumBufPool.Get().(*[24]byte)
	b := strconv.AppendInt(bp[:0], int64(sum), 10)
	if head {
		h.Set("Content-Length", smallLenStr[len(b)])
	}
	_, _ = w.Write(b)
	sumBufPool.Put(bp)
}

func baseline11(w uhttp.ResponseWriter, r *uhttp.Request) {
	sum := atoiQuery(r, "a") + atoiQuery(r, "b")
	if r.Method == uhttp.MethodPost {
		bp := bodyBufs.Get().(*[]byte)
		body, err := readAllInto((*bp)[:0], r.Body)
		if err == nil && len(body) > 0 {
			if n, aerr := strconv.Atoi(strings.TrimSpace(string(body))); aerr == nil {
				sum += n
			}
		}
		if cap(body) <= 64<<10 {
			*bp = body[:0]
			bodyBufs.Put(bp)
		}
		if err != nil {
			writeBodyError(w, err)
			return
		}
	}
	writeSum(w, sum, r.Method == uhttp.MethodHead)
}

func pipeline(w uhttp.ResponseWriter, r *uhttp.Request) {
	h := w.Header()
	h.Set("Content-Type", "text/plain")
	if r.Method == uhttp.MethodHead {
		h.Set("Content-Length", "2")
	}
	_, _ = w.WriteString("ok")
}

func echoBody(w uhttp.ResponseWriter, r *uhttp.Request) {
	h := w.Header()
	h.Set("Content-Type", "application/octet-stream")
	if r.ContentLength >= 0 {
		h.Set("Content-Length", strconv.FormatInt(r.ContentLength, 10))
	}
	_, _ = r.SpliceTo(w)
}

const maxDelayMillis = int(time.Hour / time.Millisecond)

func parseNonNegInt(s string) (int, bool) {
	if len(s) == 0 || len(s) > 18 {
		return 0, false
	}
	n := 0
	for i := 0; i < len(s); i++ {
		c := s[i]
		if c < '0' || c > '9' {
			return 0, false
		}
		n = n*10 + int(c-'0')
	}
	return n, true
}

func delay(w uhttp.ResponseWriter, r *uhttp.Request) {
	ms, ok := parseNonNegInt(r.PathValue("ms"))
	if !ok || ms > maxDelayMillis {
		w.WriteHeader(uhttp.StatusNotFound)
		return
	}
	head := r.Method == uhttp.MethodHead
	if ms == 0 {
		writeSum(w, 0, head)
		return
	}
	if !r.Chunked && r.ContentLength <= 0 {
		if d, err := uhttp.Defer(w); err == nil {
			time.AfterFunc(time.Duration(ms)*time.Millisecond, func() {
				writeSum(w, ms, head)
				d.Complete()
			})
			return
		}
	}
	time.Sleep(time.Duration(ms) * time.Millisecond)
	writeSum(w, ms, head)
}

// ---------- json-comp and json-tls ----------

type jsonScratch struct {
	seeded bool
	items  [50]ProcessedItem
	resp   ProcessResponse
	buf    bytes.Buffer
	enc    *json.Encoder
}

var jsonScratchPool = sync.Pool{New: func() any {
	s := &jsonScratch{}
	s.buf.Grow(12 << 10)
	s.enc = json.NewEncoder(&s.buf)
	s.enc.SetEscapeHTML(false)
	return s
}}

func jsonItems(w uhttp.ResponseWriter, r *uhttp.Request) {
	count, _ := strconv.Atoi(r.PathValue("count"))
	if count < 0 {
		count = 0
	}
	if count > len(dataset) {
		count = len(dataset)
	}
	m, err := strconv.Atoi(r.QueryValue("m"))
	if err != nil || m == 0 {
		m = 1
	}

	s := jsonScratchPool.Get().(*jsonScratch)
	var items []ProcessedItem
	if count <= len(s.items) {
		if !s.seeded && len(dataset) <= len(s.items) {
			for i := 0; i < len(dataset); i++ {
				s.items[i].DatasetItem = dataset[i]
			}
			s.seeded = true
		}
		items = s.items[:count]
		if s.seeded {
			for i := 0; i < count; i++ {
				d := &dataset[i]
				items[i].Total = d.Price * d.Quantity * m
			}
		} else {
			for i := 0; i < count; i++ {
				d := dataset[i]
				items[i] = ProcessedItem{DatasetItem: d, Total: d.Price * d.Quantity * m}
			}
		}
	} else {
		items = make([]ProcessedItem, count)
		for i := 0; i < count; i++ {
			d := dataset[i]
			items[i] = ProcessedItem{DatasetItem: d, Total: d.Price * d.Quantity * m}
		}
	}

	s.resp.Items = items
	s.resp.Count = count
	s.buf.Reset()
	_ = s.enc.Encode(&s.resp)
	body := s.buf.Bytes()
	if len(body) > 0 && body[len(body)-1] == '\n' {
		body = body[:len(body)-1]
	}

	w.Header().Set("Content-Type", "application/json")
	_, _ = w.Write(body)

	s.resp.Items = nil
	if s.buf.Cap() <= 64<<10 {
		jsonScratchPool.Put(s)
	}
}

// ---------- static-tls ----------

var mimeTypes = map[string]string{
	".css":   "text/css",
	".js":    "application/javascript",
	".html":  "text/html",
	".woff2": "font/woff2",
	".svg":   "image/svg+xml",
	".webp":  "image/webp",
	".json":  "application/json",
}

func parseAcceptEncoding(r *uhttp.Request) (gzipQ, brotliQ float64) {
	raw := r.Header.Get("Accept-Encoding")
	if raw == "" {
		return 0, 0
	}
	switch raw {
	case "gzip, br", "br, gzip", "gzip, deflate, br":
		return 1, 1
	case "br;q=1, gzip;q=0.8":
		return 0.8, 1
	case "gzip", "gzip, deflate":
		return 1, 0
	case "br":
		return 0, 1
	}
	header := raw
	for header != "" {
		var part string
		part, header, _ = strings.Cut(header, ",")
		name := strings.TrimSpace(part)
		q := 1.0
		if i := strings.IndexByte(name, ';'); i >= 0 {
			params := name[i+1:]
			name = strings.TrimSpace(name[:i])
			for params != "" {
				var param string
				param, params, _ = strings.Cut(params, ";")
				param = strings.TrimSpace(param)
				if len(param) >= 2 && (param[0] == 'q' || param[0] == 'Q') && param[1] == '=' {
					f, err := strconv.ParseFloat(strings.TrimSpace(param[2:]), 64)
					if err != nil || !(f >= 0 && f <= 1) {
						q = 0
					} else {
						q = f
					}
				}
			}
		}
		switch strings.ToLower(name) {
		case "gzip":
			gzipQ = q
		case "br":
			brotliQ = q
		}
	}
	return gzipQ, brotliQ
}

func openRegularFile(path string) (*os.File, int64, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, 0, err
	}
	fi, err := f.Stat()
	if err != nil {
		_ = f.Close()
		return nil, 0, err
	}
	if !fi.Mode().IsRegular() {
		_ = f.Close()
		return nil, 0, os.ErrInvalid
	}
	return f, fi.Size(), nil
}

// staticFile serves GET/HEAD /static/{name} from /data/static on every request
// so responses always follow disk updates, selecting pre-compressed .br/.gz
// siblings when accepted by the client and streaming via ResponseWriter.SendFile.
func staticFile(w uhttp.ResponseWriter, r *uhttp.Request) {
	name := r.PathValue("name")
	if name == "" || strings.Contains(name, "..") || strings.ContainsAny(name, "/\\\x00") {
		w.WriteHeader(uhttp.StatusNotFound)
		return
	}
	// RFC 9110 §14.2 / §15.5.17: reject abusive multi-range headers before VFS open.
	if rng := r.Header.Get("Range"); rng != "" && strings.Count(rng, ",") > 16 {
		w.Header().Set("Connection", "close")
		w.WriteHeader(http.StatusRequestedRangeNotSatisfiable)
		return
	}
	basePath := "/data/static/" + name

	gzipQ, brotliQ := parseAcceptEncoding(r)
	var cands [2]string
	nCand := 0
	if brotliQ > 0 && brotliQ >= gzipQ {
		cands[nCand] = "br"
		nCand++
		if gzipQ > 0 {
			cands[nCand] = "gzip"
			nCand++
		}
	} else if gzipQ > 0 {
		cands[nCand] = "gzip"
		nCand++
		if brotliQ > 0 {
			cands[nCand] = "br"
			nCand++
		}
	}

	var (
		file *os.File
		size int64
		enc  string
	)
	for i := 0; i < nCand; i++ {
		ext := ".gz"
		if cands[i] == "br" {
			ext = ".br"
		}
		if f, sz, err := openRegularFile(basePath + ext); err == nil {
			file, size, enc = f, sz, cands[i]
			break
		}
	}
	if file == nil {
		f, sz, err := openRegularFile(basePath)
		if err != nil {
			w.WriteHeader(uhttp.StatusNotFound)
			return
		}
		file, size = f, sz
	}
	defer file.Close()

	h := w.Header()
	h.Set("Vary", "Accept-Encoding")
	ct := mimeTypes[filepath.Ext(name)]
	if ct == "" {
		ct = "application/octet-stream"
	}
	h.Set("Content-Type", ct)
	if enc != "" {
		h.Set("Content-Encoding", enc)
	}
	h.Set("Content-Length", strconv.FormatInt(size, 10))
	if r.Method == uhttp.MethodHead || size <= 0 {
		w.WriteHeader(uhttp.StatusOK)
		return
	}
	if r.TLS() != nil || size <= 64<<10 {
		_, _ = w.SendFile(file, 0, size)
		return
	}
	var sc uio.SocketConn
	if c, ok := r.Context().Value(connValueKey{}).(uio.Conn); ok {
		sc, _ = uio.SocketOf(c)
	}
	if sc != nil {
		_ = sc.SetWriteBuffer(16 << 10)
		_ = sc.SetLinger(0)
	}
	bp := staticCopyPool.Get().(*[]byte)
	_, copyErr := io.CopyBuffer(struct{ io.Writer }{w}, file, *bp)
	staticCopyPool.Put(bp)
	if sc != nil && copyErr == nil {
		_ = sc.SetLinger(-1)
	}
}

type connValueKey struct{}

type rawConnCtx struct {
	c uio.Conn
}

func (x rawConnCtx) Deadline() (time.Time, bool) { return time.Time{}, false }
func (x rawConnCtx) Done() <-chan struct{}       { return nil }
func (x rawConnCtx) Err() error                  { return nil }
func (x rawConnCtx) Value(key any) any {
	if key == (connValueKey{}) {
		return x.c
	}
	return nil
}

func captureConnContext(_ context.Context, c uio.Conn) context.Context {
	return rawConnCtx{c: c}
}

var staticCopyPool = sync.Pool{New: func() any {
	b := make([]byte, 16<<10)
	return &b
}}

// ---------- compliance (/spec and /spec/headers) ----------

func writeBodyError(w uhttp.ResponseWriter, err error) {
	status := uhttp.StatusBadRequest
	switch {
	case errors.Is(err, uhttp.ErrBodyTooLarge):
		status = uhttp.StatusContentTooLarge
	case errors.Is(err, uhttp.ErrHeaderTooLarge):
		status = http.StatusRequestHeaderFieldsTooLarge
	case errors.Is(err, uhttp.ErrBodyTimeout):
		status = uhttp.StatusRequestTimeout
	}
	w.Header().Set("Connection", "close")
	w.WriteHeader(status)
}

func specGet(w uhttp.ResponseWriter, r *uhttp.Request) {
	if _, err := io.Copy(io.Discard, r.Body); err != nil {
		writeBodyError(w, err)
		return
	}
	h := w.Header()
	h.Set("Content-Type", "text/plain")
	h.Set("Content-Length", "7")
	if r.Method == uhttp.MethodHead {
		w.WriteHeader(uhttp.StatusOK)
		return
	}
	_, _ = w.WriteString("spec ok")
}

func specOptions(w uhttp.ResponseWriter, r *uhttp.Request) {
	if _, err := io.Copy(io.Discard, r.Body); err != nil {
		writeBodyError(w, err)
		return
	}
	h := w.Header()
	h.Set("Allow", "GET, HEAD, POST, OPTIONS")
	h.Set("Content-Length", "0")
	w.WriteHeader(uhttp.StatusOK)
}

func specPost(w uhttp.ResponseWriter, r *uhttp.Request) {
	body, err := io.ReadAll(r.Body)
	if err != nil {
		writeBodyError(w, err)
		return
	}
	h := w.Header()
	h.Set("Content-Type", "application/octet-stream")
	h.Set("Content-Length", strconv.Itoa(len(body)))
	if len(body) == 0 {
		w.WriteHeader(uhttp.StatusOK)
		return
	}
	_, _ = w.Write(body)
}

func specHeaders(w uhttp.ResponseWriter, r *uhttp.Request) {
	if _, err := io.Copy(io.Discard, r.Body); err != nil {
		writeBodyError(w, err)
		return
	}
	var out []byte
	for k, v := range r.Header.All() {
		out = append(out, k...)
		out = append(out, ':', ' ')
		out = append(out, v...)
		out = append(out, '\n')
	}
	h := w.Header()
	h.Set("Content-Type", "text/plain")
	h.Set("Content-Length", strconv.Itoa(len(out)))
	if r.Method == uhttp.MethodHead || len(out) == 0 {
		w.WriteHeader(uhttp.StatusOK)
		return
	}
	_, _ = w.Write(out)
}

// ---------- async-db, fortunes, and crud ----------

var (
	pgMu   sync.Mutex
	pgPool atomic.Pointer[pgxpool.Pool]
	rdb    *redis.Client
)

type dbItem struct {
	ID       int             `json:"id"`
	Name     string          `json:"name"`
	Category string          `json:"category"`
	Price    int             `json:"price"`
	Quantity int             `json:"quantity"`
	Active   bool            `json:"active"`
	Tags     json.RawMessage `json:"tags"`
	Rating   Rating          `json:"rating"`
}

type dbQueryScratch struct {
	items     []dbItem
	tags      []byte
	itemsResp itemsResponse
	listResp  crudListResponse
	buf       bytes.Buffer
	enc       *json.Encoder
}

var (
	emptyTagsJSON = json.RawMessage("[]")
	nullJSONBytes = []byte("null")
	dbItemsPool   = sync.Pool{New: func() any {
		sc := &dbQueryScratch{
			items: make([]dbItem, 0, 64),
			tags:  make([]byte, 0, 4096),
		}
		sc.buf.Grow(16 << 10)
		sc.enc = json.NewEncoder(&sc.buf)
		sc.enc.SetEscapeHTML(false)
		return sc
	}}
)

func putDBQueryScratch(sc *dbQueryScratch) {
	sc.itemsResp.Items = nil
	sc.listResp.Items = nil
	if cap(sc.items) > 256 {
		sc.items = make([]dbItem, 0, 64)
	} else {
		sc.items = sc.items[:0]
	}
	if cap(sc.tags) > 64<<10 {
		clear(sc.items[:cap(sc.items)])
		sc.tags = make([]byte, 0, 4096)
	} else {
		sc.tags = sc.tags[:0]
	}
	if sc.buf.Cap() <= 256<<10 {
		dbItemsPool.Put(sc)
	}
}

const (
	itemColumns = "id, name, category, price, quantity, active, tags, rating_score, rating_count"
	crudTTL     = 200 * time.Millisecond
	dbTimeout   = 5 * time.Second
)

// loadPgPool sizes a standard pgxpool strictly from DATABASE_MAX_CONN (leaving
// an 8-connection margin for Postgres superuser slots and harness probes).
func loadPgPool() *pgxpool.Pool {
	if p := pgPool.Load(); p != nil {
		return p
	}
	url := os.Getenv("DATABASE_URL")
	if url == "" {
		return nil
	}
	pgMu.Lock()
	defer pgMu.Unlock()
	if p := pgPool.Load(); p != nil {
		return p
	}
	cfg, err := pgxpool.ParseConfig(url)
	if err != nil {
		log.Printf("database url: %v", err)
		return nil
	}
	budget := 256
	if v := os.Getenv("DATABASE_MAX_CONN"); v != "" {
		if n, err := strconv.Atoi(v); err == nil && n > 0 {
			budget = n
		}
	}
	maxConns := budget - 8
	if maxConns < 1 {
		maxConns = 1
	}
	cfg.MaxConns = int32(maxConns)
	p, err := pgxpool.NewWithConfig(context.Background(), cfg)
	if err != nil {
		log.Printf("database pool: %v", err)
		return nil
	}
	pgPool.Store(p)
	return p
}

func closePgPool() {
	pgMu.Lock()
	p := pgPool.Swap(nil)
	pgMu.Unlock()
	if p != nil {
		p.Close()
	}
}

func loadRedis() {
	url := os.Getenv("REDIS_URL")
	if url == "" {
		return
	}
	opt, err := redis.ParseURL(url)
	if err != nil {
		log.Printf("redis url: %v", err)
		return
	}
	rdb = redis.NewClient(opt)
}

func queryItemsInto(ctx context.Context, p *pgxpool.Pool, sc *dbQueryScratch, sql string, args ...any) ([]dbItem, error) {
	rows, err := p.Query(ctx, sql, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	items := sc.items[:0]
	tagsBuf := sc.tags[:0]
	for rows.Next() {
		var it dbItem
		var tags []byte
		if err := rows.Scan(&it.ID, &it.Name, &it.Category, &it.Price, &it.Quantity,
			&it.Active, &tags, &it.Rating.Score, &it.Rating.Count); err != nil {
			clear(items)
			sc.items = items[:0]
			sc.tags = tagsBuf[:0]
			return nil, err
		}
		if len(tags) > 0 && !bytes.Equal(tags, nullJSONBytes) {
			off := len(tagsBuf)
			tagsBuf = append(tagsBuf, tags...)
			it.Tags = tagsBuf[off:len(tagsBuf):len(tagsBuf)]
		} else {
			it.Tags = emptyTagsJSON
		}
		items = append(items, it)
	}
	sc.items = items
	sc.tags = tagsBuf
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return items, nil
}

func queryInt(r *uhttp.Request, name string, fallback int) int {
	v := r.QueryValue(name)
	if v == "" {
		return fallback
	}
	n, err := strconv.Atoi(v)
	if err != nil {
		return fallback
	}
	return n
}

func clamp(v, lo, hi int) int {
	if v < lo {
		return lo
	}
	if v > hi {
		return hi
	}
	return v
}

func writeJSON(w uhttp.ResponseWriter, status int, v any) {
	body, err := json.Marshal(v)
	if err != nil {
		w.WriteHeader(http.StatusInternalServerError)
		return
	}
	h := w.Header()
	h.Set("Content-Type", "application/json")
	h.Set("Content-Length", strconv.Itoa(len(body)))
	w.WriteHeader(status)
	_, _ = w.Write(body)
}

func dbContext() (context.Context, context.CancelFunc) {
	return context.WithTimeout(context.Background(), dbTimeout)
}

func writeScratchJSON(w uhttp.ResponseWriter, status int, sc *dbQueryScratch, v any) {
	sc.buf.Reset()
	if err := sc.enc.Encode(v); err != nil {
		w.WriteHeader(http.StatusInternalServerError)
		return
	}
	body := sc.buf.Bytes()
	if len(body) > 0 && body[len(body)-1] == '\n' {
		body = body[:len(body)-1]
	}
	h := w.Header()
	h.Set("Content-Type", "application/json")
	h.Set("Content-Length", strconv.Itoa(len(body)))
	if status != http.StatusOK {
		w.WriteHeader(status)
	}
	_, _ = w.Write(body)
}

type itemsResponse struct {
	Items []dbItem `json:"items"`
	Count int      `json:"count"`
}

const emptyItems = `{"items":[],"count":0}`

func writeEmptyItems(w uhttp.ResponseWriter) {
	h := w.Header()
	h.Set("Content-Type", "application/json")
	h.Set("Content-Length", strconv.Itoa(len(emptyItems)))
	_, _ = w.WriteString(emptyItems)
}

func asyncDb(w uhttp.ResponseWriter, r *uhttp.Request) {
	p := loadPgPool()
	if p == nil {
		writeEmptyItems(w)
		return
	}
	ctx, cancel := dbContext()
	defer cancel()
	sc := dbItemsPool.Get().(*dbQueryScratch)
	items, err := queryItemsInto(ctx, p, sc,
		"SELECT "+itemColumns+" FROM items WHERE price BETWEEN $1 AND $2 LIMIT $3",
		queryInt(r, "min", 10), queryInt(r, "max", 50),
		clamp(queryInt(r, "limit", 50), 1, 50))
	if err != nil {
		putDBQueryScratch(sc)
		writeEmptyItems(w)
		return
	}
	sc.itemsResp = itemsResponse{Items: items, Count: len(items)}
	writeScratchJSON(w, http.StatusOK, sc, &sc.itemsResp)
	putDBQueryScratch(sc)
}

type Fortune struct {
	ID      int
	Message string
}

var fortunesSlicePool = sync.Pool{New: func() any {
	s := make([]Fortune, 0, 256)
	return &s
}}

var fortunesBufPool = sync.Pool{New: func() any {
	b := &bytes.Buffer{}
	b.Grow(32 << 10)
	return b
}}

func fortunes(w uhttp.ResponseWriter, r *uhttp.Request) {
	p := loadPgPool()
	if p == nil {
		w.WriteHeader(http.StatusInternalServerError)
		return
	}
	ctx, cancel := dbContext()
	defer cancel()

	rows, err := p.Query(ctx, "SELECT id, message FROM fortune")
	if err != nil {
		w.WriteHeader(http.StatusInternalServerError)
		return
	}
	sp := fortunesSlicePool.Get().(*[]Fortune)
	list := (*sp)[:0]
	for rows.Next() {
		var f Fortune
		if err := rows.Scan(&f.ID, &f.Message); err != nil {
			rows.Close()
			if cap(list) <= 512 {
				*sp = list[:0]
				fortunesSlicePool.Put(sp)
			}
			w.WriteHeader(http.StatusInternalServerError)
			return
		}
		list = append(list, f)
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		if cap(list) <= 512 {
			*sp = list[:0]
			fortunesSlicePool.Put(sp)
		}
		w.WriteHeader(http.StatusInternalServerError)
		return
	}

	list = append(list, Fortune{
		ID:      0,
		Message: "Additional fortune added at request time.",
	})
	slices.SortFunc(list, func(a, b Fortune) int {
		return strings.Compare(a.Message, b.Message)
	})

	buf := fortunesBufPool.Get().(*bytes.Buffer)
	buf.Reset()
	err = fortunesPage(list).Render(context.Background(), buf)

	if cap(list) <= 512 {
		*sp = list[:0]
		fortunesSlicePool.Put(sp)
	}
	if err != nil {
		if buf.Cap() <= 256<<10 {
			fortunesBufPool.Put(buf)
		}
		w.WriteHeader(http.StatusInternalServerError)
		return
	}

	out := buf.Bytes()
	h := w.Header()
	h.Set("Content-Type", "text/html; charset=utf-8")
	h.Set("Content-Length", strconv.Itoa(len(out)))
	if r.Method == uhttp.MethodHead {
		w.WriteHeader(uhttp.StatusOK)
	} else {
		_, _ = w.Write(out)
	}
	if buf.Cap() <= 256<<10 {
		fortunesBufPool.Put(buf)
	}
}

type crudListResponse struct {
	Items []dbItem `json:"items"`
	Total int      `json:"total"`
	Page  int      `json:"page"`
	Limit int      `json:"limit"`
}

type crudItemResponse struct {
	ID       int    `json:"id"`
	Name     string `json:"name"`
	Category string `json:"category"`
	Price    int    `json:"price"`
	Quantity int    `json:"quantity"`
}

type crudUpdateResponse struct {
	ID       int    `json:"id"`
	Name     string `json:"name"`
	Price    int    `json:"price"`
	Quantity int    `json:"quantity"`
}

func dbUnavailable(w uhttp.ResponseWriter) {
	writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "DB not available"})
}

func dbQueryFailed(w uhttp.ResponseWriter) {
	writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "query failed"})
}

func crudList(w uhttp.ResponseWriter, r *uhttp.Request) {
	p := loadPgPool()
	if p == nil {
		dbUnavailable(w)
		return
	}
	category := r.QueryValue("category")
	if category == "" {
		category = "electronics"
	}
	page := queryInt(r, "page", 1)
	if page < 1 {
		page = 1
	}
	limit := clamp(queryInt(r, "limit", 10), 1, 50)
	ctx, cancel := dbContext()
	defer cancel()
	sc := dbItemsPool.Get().(*dbQueryScratch)
	items, err := queryItemsInto(ctx, p, sc,
		"SELECT "+itemColumns+" FROM items WHERE category = $1 ORDER BY id LIMIT $2 OFFSET $3",
		category, limit, (page-1)*limit)
	if err != nil {
		putDBQueryScratch(sc)
		dbQueryFailed(w)
		return
	}
	sc.listResp = crudListResponse{Items: items, Total: len(items), Page: page, Limit: limit}
	writeScratchJSON(w, http.StatusOK, sc, &sc.listResp)
	putDBQueryScratch(sc)
}

type crudBody struct {
	ID       int    `json:"id"`
	Name     string `json:"name"`
	Category string `json:"category"`
	Price    int    `json:"price"`
	Quantity int    `json:"quantity"`
}

func readCrudBody(r *uhttp.Request) (crudBody, error) {
	var b crudBody
	body, err := io.ReadAll(r.Body)
	if err != nil {
		return b, err
	}
	err = json.Unmarshal(body, &b)
	return b, err
}

func crudCreate(w uhttp.ResponseWriter, r *uhttp.Request) {
	p := loadPgPool()
	if p == nil {
		dbUnavailable(w)
		return
	}
	b, err := readCrudBody(r)
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "insert failed"})
		return
	}
	if b.Name == "" {
		b.Name = "New Product"
	}
	if b.Category == "" {
		b.Category = "test"
	}
	ctx, cancel := dbContext()
	defer cancel()
	var id int
	err = p.QueryRow(ctx,
		`INSERT INTO items (id, name, category, price, quantity, active, tags, rating_score, rating_count)
		 VALUES ($1, $2, $3, $4, $5, true, '["bench"]', 0, 0)
		 ON CONFLICT (id) DO UPDATE SET name = $2, price = $4, quantity = $5 RETURNING id`,
		b.ID, b.Name, b.Category, b.Price, b.Quantity).Scan(&id)
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "insert failed"})
		return
	}
	if rdb != nil {
		rdb.Del(ctx, "crud:"+strconv.Itoa(id))
	}
	writeJSON(w, http.StatusCreated, crudItemResponse{
		ID: id, Name: b.Name, Category: b.Category, Price: b.Price, Quantity: b.Quantity,
	})
}

func crudRead(w uhttp.ResponseWriter, r *uhttp.Request) {
	p := loadPgPool()
	if p == nil {
		dbUnavailable(w)
		return
	}
	id, ok := parseNonNegInt(r.PathValue("id"))
	if !ok {
		w.WriteHeader(http.StatusNotFound)
		return
	}
	ctx, cancel := dbContext()
	defer cancel()
	key := "crud:" + strconv.Itoa(id)
	if rdb != nil {
		if hit, err := rdb.Get(ctx, key).Result(); err == nil && hit != "" {
			h := w.Header()
			h.Set("Content-Type", "application/json")
			h.Set("Content-Length", strconv.Itoa(len(hit)))
			h.Set("X-Cache", "HIT")
			_, _ = w.WriteString(hit)
			return
		}
	}
	sc := dbItemsPool.Get().(*dbQueryScratch)
	items, err := queryItemsInto(ctx, p, sc, "SELECT "+itemColumns+" FROM items WHERE id = $1 LIMIT 1", id)
	if err != nil {
		putDBQueryScratch(sc)
		dbQueryFailed(w)
		return
	}
	if len(items) == 0 {
		putDBQueryScratch(sc)
		w.WriteHeader(http.StatusNotFound)
		return
	}
	body, err := json.Marshal(items[0])
	putDBQueryScratch(sc)
	if err != nil {
		w.WriteHeader(http.StatusInternalServerError)
		return
	}
	if rdb != nil {
		rdb.Set(ctx, key, body, crudTTL)
	}
	h := w.Header()
	h.Set("Content-Type", "application/json")
	h.Set("Content-Length", strconv.Itoa(len(body)))
	h.Set("X-Cache", "MISS")
	_, _ = w.Write(body)
}

func crudUpdate(w uhttp.ResponseWriter, r *uhttp.Request) {
	p := loadPgPool()
	if p == nil {
		dbUnavailable(w)
		return
	}
	id, ok := parseNonNegInt(r.PathValue("id"))
	if !ok {
		w.WriteHeader(http.StatusNotFound)
		return
	}
	b, err := readCrudBody(r)
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "update failed"})
		return
	}
	if b.Name == "" {
		b.Name = "Updated"
	}
	ctx, cancel := dbContext()
	defer cancel()
	tag, err := p.Exec(ctx,
		"UPDATE items SET name = $1, price = $2, quantity = $3 WHERE id = $4",
		b.Name, b.Price, b.Quantity, id)
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "update failed"})
		return
	}
	if tag.RowsAffected() == 0 {
		w.WriteHeader(http.StatusNotFound)
		return
	}
	if rdb != nil {
		rdb.Del(ctx, "crud:"+strconv.Itoa(id))
	}
	writeJSON(w, http.StatusOK, crudUpdateResponse{ID: id, Name: b.Name, Price: b.Price, Quantity: b.Quantity})
}

// ---------- TLS configuration and live certificate rotation ----------

var tls12AEADCiphers = []uint16{
	tls.TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256,
	tls.TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256,
	tls.TLS_ECDHE_ECDSA_WITH_AES_256_GCM_SHA384,
	tls.TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384,
	tls.TLS_ECDHE_ECDSA_WITH_CHACHA20_POLY1305_SHA256,
	tls.TLS_ECDHE_RSA_WITH_CHACHA20_POLY1305_SHA256,
}

type certReloader struct {
	certPath  string
	keyPath   string
	lastCheck atomic.Int64
	current   atomic.Pointer[tls.Certificate]
	mu        sync.Mutex
	certInfo  os.FileInfo
	keyInfo   os.FileInfo
}

func newCertReloader(certPath, keyPath string) (*certReloader, bool) {
	ci, err := os.Stat(certPath)
	if err != nil {
		return nil, false
	}
	ki, err := os.Stat(keyPath)
	if err != nil {
		return nil, false
	}
	pair, err := tls.LoadX509KeyPair(certPath, keyPath)
	if err != nil {
		log.Printf("tls keypair (%s, %s): %v", certPath, keyPath, err)
		return nil, false
	}
	cr := &certReloader{
		certPath: certPath,
		keyPath:  keyPath,
		certInfo: ci,
		keyInfo:  ki,
	}
	cr.current.Store(&pair)
	cr.lastCheck.Store(time.Now().UnixNano())
	return cr, true
}

func (cr *certReloader) getCertificate(*tls.ClientHelloInfo) (*tls.Certificate, error) {
	now := time.Now().UnixNano()
	prev := cr.lastCheck.Load()
	if now-prev < int64(200*time.Millisecond) || !cr.lastCheck.CompareAndSwap(prev, now) {
		return cr.current.Load(), nil
	}

	cr.mu.Lock()
	defer cr.mu.Unlock()

	ci, err1 := os.Stat(cr.certPath)
	ki, err2 := os.Stat(cr.keyPath)
	if err1 != nil || err2 != nil {
		cr.lastCheck.Store(0)
		return cr.current.Load(), nil
	}
	if os.SameFile(cr.certInfo, ci) &&
		os.SameFile(cr.keyInfo, ki) &&
		ci.ModTime().Equal(cr.certInfo.ModTime()) &&
		ki.ModTime().Equal(cr.keyInfo.ModTime()) &&
		ci.Size() == cr.certInfo.Size() &&
		ki.Size() == cr.keyInfo.Size() {
		return cr.current.Load(), nil
	}

	pair, err := tls.LoadX509KeyPair(cr.certPath, cr.keyPath)
	if err != nil {
		// Cert and key may be mid-swap across two rename syscalls; keep serving
		// the last valid pair and re-check on the next handshake.
		cr.lastCheck.Store(0)
		return cr.current.Load(), nil
	}
	cr.certInfo = ci
	cr.keyInfo = ki
	cr.current.Store(&pair)
	return &pair, nil
}

func serverOptions(handler uhttp.Handler, readBuf, maxOutbound int, writeTimeout time.Duration) uhttp.Options {
	return uhttp.Options{
		Handler:             handler,
		ReusePort:           true,
		ReadBufferSize:      readBuf,
		MaxBodyBytes:        1 << 20,
		MaxOutboundBuffered: maxOutbound,
		BodyTimeout:         10 * time.Second,
		WriteTimeout:        writeTimeout,
	}
}

func startTLSServer(addr string, handler uhttp.Handler, tlsCfg *tls.Config) *uhttp.Server {
	srv := uhttp.NewServer(serverOptions(handler, 32<<10, 256<<10, 5*time.Second))
	go func() {
		if err := srv.Serve(); err != nil {
			log.Printf("tls server %s: %v", addr, err)
		}
	}()
	layer := utls.ServerLayer(utls.LayerOptions{
		TLSConfig: tlsCfg,
		// Small fixed-length bodies up to uhttp's 256 KiB inline body window
		// are buffered whole before dispatching the handler, so staging must
		// exceed that window.
		StagingBound: 256<<10 + 64<<10,
	})
	deadline := time.Now().Add(5 * time.Second)
	for {
		if _, err := srv.Listen(addr, uio.WithLayers(layer)); err == nil {
			return srv
		} else if time.Now().After(deadline) {
			log.Printf("tls listen %s: %v", addr, err)
			_ = srv.Close()
			return nil
		}
		time.Sleep(time.Millisecond)
	}
}

func loadStaticTLSConfig(certPath, keyPath string) (*tls.Config, bool) {
	if _, err := os.Stat(certPath); err != nil {
		return nil, false
	}
	if _, err := os.Stat(keyPath); err != nil {
		return nil, false
	}
	pair, err := tls.LoadX509KeyPair(certPath, keyPath)
	if err != nil {
		log.Printf("tls keypair (%s, %s): %v", certPath, keyPath, err)
		return nil, false
	}
	return &tls.Config{
		MinVersion:   tls.VersionTLS12,
		CipherSuites: tls12AEADCiphers,
		NextProtos:   []string{"http/1.1"},
		Certificates: []tls.Certificate{pair},
	}, true
}

func main() {
	loadDataset()
	_ = loadPgPool()
	loadRedis()

	handler := newHandler()

	addr := os.Getenv("UIO_H1_ADDR")
	if addr == "" {
		addr = ":8080"
	}
	plainOpts := serverOptions(handler, 0, 32<<10, 2*time.Second)
	plainOpts.ConnContext = captureConnContext
	server := uhttp.NewServer(plainOpts)

	var tlsServer *uhttp.Server
	if cfg, ok := loadStaticTLSConfig("/certs/server.crt", "/certs/server.key"); ok {
		tlsAddr := os.Getenv("UIO_H1_TLS_ADDR")
		if tlsAddr == "" {
			tlsAddr = ":8081"
		}
		tlsServer = startTLSServer(tlsAddr, handler, cfg)
	}

	var tlsCheckServer *uhttp.Server
	if cr, ok := newCertReloader("/certs-tls/server.crt", "/certs-tls/server.key"); ok {
		tlsCheckAddr := os.Getenv("UIO_H1_TLS_CHECK_ADDR")
		if tlsCheckAddr == "" {
			tlsCheckAddr = ":9000"
		}
		tlsCheckServer = startTLSServer(tlsCheckAddr, handler, &tls.Config{
			MinVersion:     tls.VersionTLS12,
			CipherSuites:   tls12AEADCiphers,
			NextProtos:     []string{"http/1.1"},
			GetCertificate: cr.getCertificate,
		})
	}

	stop := make(chan os.Signal, 1)
	signal.Notify(stop, syscall.SIGINT, syscall.SIGTERM)
	go func() {
		<-stop
		if tlsCheckServer != nil {
			_ = tlsCheckServer.Close()
		}
		if tlsServer != nil {
			_ = tlsServer.Close()
		}
		_ = server.Close()
	}()

	err := server.Serve(addr)
	if tlsCheckServer != nil {
		_ = tlsCheckServer.Close()
	}
	if tlsServer != nil {
		_ = tlsServer.Close()
	}
	closePgPool()
	if rdb != nil {
		_ = rdb.Close()
	}
	if err != nil {
		log.Fatal(err)
	}
}
