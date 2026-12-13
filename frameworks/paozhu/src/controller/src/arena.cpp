#include "httppeer.h"
#include "static_mem_cache.hpp"
#include "http_mime.h"
#include "func.h"
#include "types/arena_json.h"
#include "json_reflect_headers.h"
#include "types/arena_json_view.h"
#include "gzip.h"
#include "https_brotli.h"

#include <asio/steady_timer.hpp>
#include <asio/this_coro.hpp>
#include <asio/use_awaitable.hpp>
#include <zlib.h>

#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <string>
#include <utility>
#include <vector>

// HttpArena handlers for the paozhu clean scaffold.
//
// Routes are picked up by paozhu_pre at build time: every //@urlpath(...)
// annotation registers the function that follows it. Path parameters must be
// the last segment, so /json/:count and /delay/:ms are registered as the fixed
// prefixes /json and /delay with a parameter-name table. /static/* carries no
// route here: the router misses the dotted URL and the native static path
// serves /data/static/<file> from the three-tier cache.
namespace
{

std::vector<http::arena_item_t> load_dataset()
{
    // macOS 压测根目录只读：ARENA_DATASET 指路，缺省仍走容器内 /data 路径。
    const char *env = std::getenv("ARENA_DATASET");
    std::ifstream in(env && *env ? env : "/data/dataset.json", std::ios::binary);
    if (!in)
    {
        return {};
    }
    const std::string raw((std::istreambuf_iterator<char>(in)),
                          std::istreambuf_iterator<char>());
    std::vector<http::arena_item_t> items;
    http::json_decode(items, raw);
    return items;
}

const std::vector<http::arena_item_t> &dataset()
{
    // Function-local static: initialized once, thread-safe under C++11+.
    static const std::vector<http::arena_item_t> items = load_dataset();
    return items;
}

long long body_number(const std::string &body)
{
    char buf[32];
    const std::size_t n = body.size() < sizeof(buf) - 1 ? body.size() : sizeof(buf) - 1;
    for (std::size_t i = 0; i < n; ++i)
    {
        buf[i] = body[i];
    }
    buf[n] = '\0';
    const char *p = buf;
    while (*p != '\0' && static_cast<unsigned char>(*p) <= ' ')
    {
        ++p;
    }
    char *end = nullptr;
    const long long value = std::strtoll(p, &end, 10);
    return end == p ? 0 : value;
}

// Raw (non-form, non-JSON) request bodies stay in peer->rawcontent while they
// fit in CONST_HTTP_RAW_POST_SIZE (2 MB, http_parse.cpp posttype 5); only larger
// ones are spilled to a temp file. Return the in-memory bytes when present,
// otherwise read the spilled file and unlink it right away. The benchmark's POST
// bodies are a few bytes, so the file branch is the >2 MB case.
std::string raw_body(const std::shared_ptr<http::httppeer> &peer)
{
    if (!peer->rawcontent.empty())
    {
        return peer->rawcontent;
    }
    const std::string path = peer->files["rawcontent"]["tempfile"].to_string();
    if (path.empty())
    {
        return {};
    }
    std::ifstream in(path, std::ios::binary);
    const std::string body((std::istreambuf_iterator<char>(in)),
                           std::istreambuf_iterator<char>());
    std::remove(path.c_str());
    return body;
}

}  // namespace

namespace http
{

// Parse endpoint for HttpArena resilience parser-differential attacks.
// The framework parses the request body (form-urlencoded, multipart, raw)
// before the handler is invoked; we just return 200. The attacker-supplied
// Content-Encoding header (gzip/deflate) is not auto-decoded by the framework
// so decompression-bomb and decomp-codec-bypass can't explode here — the
// payload travels as raw bytes. hashdos/multipart-flood are bounded by the
// framework-level field/part cap added in cost_define.h.
//@urlpath(null,parse)
asio::awaitable<std::string> arena_parse(std::shared_ptr<httppeer> peer)
{
    peer->status(200);
    peer->type("text/plain");
    peer->output = "ok";
    co_return "";
}

//@urlpath(null,pipeline)
asio::awaitable<std::string> arena_pipeline(std::shared_ptr<httppeer> peer)
{
    peer->type("text/plain");
    peer->output = "ok";
    co_return "";
}

//@urlpath(null,echo)
asio::awaitable<std::string> arena_echo(std::shared_ptr<httppeer> peer)
{
    // Echo the raw request body byte-for-byte (8gbit profile). raw_body covers
    // both the in-memory fast path and the >2MB spilled file; chunked framing is
    // decoded by the parser into rawcontent. An empty body echoes as 200 empty.
    peer->type("application/octet-stream");
    peer->output = raw_body(peer);
    co_return "";
}

// HttpArena protocol-compliance route (h1/h2 suites).
// GET/HEAD: fixed text body >= 5 bytes (h2spec skips a flow-control test below 5).
// POST: byte-for-byte raw body echo, through the same parser API as /echo.
// OPTIONS: 200 with Allow; the core closes the connection if a body was sent
// rather than leave unread bytes that could be parsed as a second request.
//@urlpath(null,spec)
asio::awaitable<std::string> arena_spec(std::shared_ptr<httppeer> peer)
{
    peer->status(200);
    if (peer->method == static_cast<unsigned char>(HEAD_METHOD::HEAD) ||
        peer->method == static_cast<unsigned char>(HEAD_METHOD::GET))
    {
        peer->type("text/plain");
        peer->output = "spec ok";
    }
    else if (peer->method == static_cast<unsigned char>(HEAD_METHOD::POST))
    {
        peer->type("application/octet-stream");
        peer->output = raw_body(peer);
    }
    else if (peer->method == static_cast<unsigned char>(HEAD_METHOD::OPTIONS))
    {
        peer->set_header("Allow", "GET, HEAD, POST, OPTIONS");
        peer->type("text/plain");
        peer->output.clear();
    }
    co_return "";
}

// Header echo: one `Name: Value` line per received header, in any order/case.
// Read the body even though it is discarded, so POST bodies go through the
// normal parser path and any >2MB spilled temp file is cleaned up.
//@urlpath(null,spec/headers)
asio::awaitable<std::string> arena_spec_headers(std::shared_ptr<httppeer> peer)
{
    raw_body(peer);
    peer->status(200);
    peer->type("text/plain");
    std::string out;
    for (const auto &kv : peer->header)
    {
        out += kv.first;
        out += ": ";
        out += kv.second;
        out.push_back('\n');
    }
    peer->output = std::move(out);
    co_return "";
}

//@urlpath(null,baseline11)
asio::awaitable<std::string> arena_baseline11(std::shared_ptr<httppeer> peer)
{
    // get is parsed from the querystring at request time; sum every value.
    // is_object() guards as_object(), which would otherwise allocate on NIL.
    long long sum = 0;
    if (peer->get.is_object())
    {
        for (const auto &kv : peer->get.as_object())
        {
            sum += kv.second.to_int();
        }
    }
    if (peer->method == POST)
    {
        sum += body_number(raw_body(peer));
    }
    peer->type("text/plain");
    peer->output = std::to_string(sum);
    co_return "";
}

//@urlpath(null,baseline2)
asio::awaitable<std::string> arena_baseline2(std::shared_ptr<httppeer> peer)
{
    long long sum = 0;
    if (peer->get.is_object())
    {
        for (const auto &kv : peer->get.as_object())
        {
            sum += kv.second.to_int();
        }
    }
    peer->type("text/plain");
    peer->output = std::to_string(sum);
    co_return "";
}

//@urlpath(null,json/:count)
asio::awaitable<std::string> arena_json(std::shared_ptr<httppeer> peer)
{
    const std::vector<http::arena_item_t> &items = dataset();
    const long long count      = peer->get["count"].to_int();
    const obj_val &g           = peer->get;
    const long long multiplier = g["m"].is_null() ? 1 : g["m"].to_int();

    peer->type("application/json");
    if (items.empty() || count < 1 || count > static_cast<long long>(items.size()))
    {
        peer->status(400);
        peer->output = "{}";
        co_return "";
    }
    // Zero-copy: response_view wraps the immutable dataset vector with a
    // per-request slice size; the encode callback fills the computed total
    // field on a stack-allocated item view, no item copy, no response struct.
    peer->output.clear();
    peer->output.reserve(32 + static_cast<std::size_t>(count) * 256);
    http::json_encode(
        peer->output,
        http::arena_response_view_t{&items, static_cast<unsigned int>(count)},
        [multiplier](http::arena_item_t_view_t &v) {
            v.total = static_cast<long long>(v.src->price) * v.src->quantity * multiplier;
        },
        false);

    // see frameworks/actix/src/main.rs L309
    // Fastest compression: gzip Z_BEST_SPEED=1 / brotli quality=1
    if (peer->state.br)
    {
        std::string compressed;
        if (http::brotli_encode(peer->output, compressed, 1))
        {
            peer->output = std::move(compressed);
            peer->compress = 2;
        }
    }
    else if (peer->state.gzip)
    {
        std::string compressed;
        if (http::compress(peer->output.data(), peer->output.size(), compressed, Z_BEST_SPEED) == Z_OK)
        {
            peer->output = std::move(compressed);
            peer->compress = 1;
        }
    }

    co_return "";
}

////@urlpath(null,hotcachestaticfile)
// asio::awaitable<std::string> arena_hotcachestaticfile(std::shared_ptr<httppeer> peer)
// {
//     // 框架三层静态缓存的批量预热入口：一次请求把 /data/static 下所有
//     // ≤512KB 的源文件装进全局 L1（raw + .br/.gz 兄弟槽）。HttpArena 容器
//     // 固定 wwwpath=/data，与 server.conf 一致，硬编码省掉每次请求的 sitepath
//     // 拷贝和 '/' 补全。键与 get_fileinfo() 拼 sendfilename 逐字节对齐。
//     std::string root = "/data/static";

//     unsigned int warmed = 0;
//     unsigned int skipped = 0;
//     std::error_code ec;
//     std::filesystem::directory_iterator it(root, std::filesystem::directory_options::skip_permission_denied, ec);
//     while (!ec && it != std::filesystem::directory_iterator{})
//     {
//         const std::string path = it->path().string();
//         const std::string ext  = get_fileext(path);
//         it.increment(ec);
//         if (ext == "br" || ext == "gz")
//         {
//             continue; // 兄弟文件随源文件一起挂进对应 codec 槽
//         }
//         struct stat st {};
//         if (::stat(path.c_str(), &st) != 0 || !S_ISREG(st.st_mode) || st.st_size <= 0 ||
//             static_cast<std::size_t>(st.st_size) > STATIC_MEM_MAX_FILE_SIZE)
//         {
//             ++skipped;
//             continue;
//         }
//         auto entry = static_mem_lookup(path, st);
//         if (!entry)
//         {
//             std::string content;
//             if (static_mem_read_file(path, st, content))
//             {
//                 entry = static_mem_store_raw(path, st, std::move(content));
//             }
//         }
//         if (!entry)
//         {
//             ++skipped;
//             continue;
//         }
//         if (mime_compress.count(ext) > 0)
//         {
//             // 一站式预热：读源旁 .br/.gz、挂 L1 双槽，并由框架把正文镜像进
//             // temp/statichtml 的 L2 缓存目录；业务目录保持只读。
//             static_mem_warmup_compressed_both(entry, path, st);
//         }
//         ++warmed;
//     }
//     peer->status(200);
//     peer->type("text/plain");
//     peer->output = "warm=" + std::to_string(warmed) + " skip=" + std::to_string(skipped);
//     co_return "";
// }

//@urlpath(null,delay/:ms)
asio::awaitable<std::string> arena_delay(std::shared_ptr<httppeer> peer)
{
    // Echo the raw path parameter: /delay/0 must answer "0", not a default.
    const std::string text = peer->get["ms"].to_string();
    char *end              = nullptr;
    const long long asked  = std::strtoll(text.c_str(), &end, 10);
    long long ms           = (end == text.c_str() || asked < 0) ? 0 : asked;
    if (ms > 5000)
    {
        ms = 5000;
    }

    // One timer per request, suspended on the coroutine's own executor. The
    // async profile holds 32K connections, so a blocking sleep here would
    // exhaust the io threads long before the first response is written.
    if (ms > 0)
    {
        auto executor       = co_await asio::this_coro::executor;
        asio::steady_timer timer(executor);
        timer.expires_after(std::chrono::milliseconds(ms));
        co_await timer.async_wait(asio::use_awaitable);
    }

    peer->type("text/plain");
    peer->output = text;
    co_return "";
}

// 目录预压缩入口：硬编码 /data/static（与 server.conf wwwpath 对齐），
// 递归扫描源旁 .br/.gz 优先、没有则进程内现压 gzip + brotli，
// 结果只落 temp/statichtml L2，不挂 L1 内存缓存。
// 典型用法：部署后手动 POST /try_compressed，把静态资源 L2 先铺好再放流量。
// Pre-compress /data/static: prefer source-side siblings, compress in-process
// as fallback. Results land only in L2 disk cache, no L1 memory.
//@urlpath(null,try_compressed)
asio::awaitable<std::string> arena_try_compressed(std::shared_ptr<httppeer> peer)
{
    peer->type("text/plain");
    // see frameworks/actix/src/main.rs L401
    const std::size_t n = http::try_compressed("/data/static");
    peer->output = "try_compressed /data/static files=" + std::to_string(n);
    co_return "";
}

}  // namespace http
