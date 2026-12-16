// crocket entry for HttpArena: routes are annotated functions discovered by
// reflection, query strings bind onto structs, Json<T> is the response.

#include <crocket/crocket.hpp>

#include <algorithm>
#include <chrono>
#include <charconv>
#include <cstdint>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <string>
#include <string_view>
#include <vector>

using namespace crocket;

namespace arena {

struct Rating {
  std::int64_t score;
  std::int64_t count;
};

// One struct for the dataset row and the response item: `total` is absent in
// /data/dataset.json and filled in per request.
struct Item {
  std::int64_t id;
  std::string name;
  std::string category;
  std::int64_t price;
  std::int64_t quantity;
  bool active;
  std::vector<std::string> tags;
  Rating rating;
  std::int64_t total = 0;
};

struct Items {
  std::vector<Item> items;
  std::size_t count;
};

struct Dataset {
  std::vector<Item> items;
};

struct Operands {
  std::int64_t a = 0;
  std::int64_t b = 0;
};

struct Multiplier {
  std::int64_t m = 1;
};

auto body_value(std::string_view body) -> std::int64_t {
  std::int64_t n = 0;
  std::from_chars(body.data(), body.data() + body.size(), n);
  return n;
}

[[= http::get("/baseline11")]]
auto baseline_get(Query<Operands> q) -> std::string { return std::to_string(q->a + q->b); }

[[= http::post("/baseline11")]]
auto baseline_post(Query<Operands> q, const Request& req) -> std::string {
  return std::to_string(q->a + q->b + body_value(req.body));
}

[[= http::get("/pipeline")]]
auto pipeline() -> std::string { return "ok"; }

[[= http::get("/delay/{ms}")]]
auto delay(std::uint32_t ms) -> Task<std::string> {
  if (ms > 0) co_await sleep_for(std::chrono::milliseconds(ms));
  co_return std::to_string(ms);
}

[[= http::get("/json/{count}")]]
auto json_items(State<Dataset> data, std::size_t count, Query<Multiplier> q) -> Json<Items> {
  count = std::min(count, data->items.size());
  Items out{.items = {data->items.begin(), data->items.begin() + count}, .count = count};
  for (auto& item : out.items) item.total = item.price * item.quantity * q->m;
  return Json{std::move(out)};
}

struct Reorder {
  std::uint64_t k = 0;
};

// Rebuilds the document with every array, at every depth, reversed and then
// rotated right by k places. json::Value hands out its arrays and objects as
// const, so the reordered document is built rather than changed in place.
auto reorder(const json::Value& v, std::uint64_t k) -> json::Value {
  if (v.is_array()) {
    json::Array out;
    for (const auto& element : v.as_array()) out.push_back(reorder(element, k));
    if (out.size() >= 2) {
      std::ranges::reverse(out);
      const auto shift = static_cast<std::ptrdiff_t>(k % out.size());
      std::rotate(out.begin(), out.end() - shift, out.end());
    }
    return json::Value{std::move(out)};
  }
  if (v.is_object()) {
    json::Object out;
    for (const auto& [key, member] : v.as_object()) out.emplace_back(key, reorder(member, k));
    return json::Value{std::move(out)};
  }
  return v;
}

// The body is read into json::Value, crocket's document type for JSON whose
// shape isn't known, and written back from it. Malformed JSON is refused by
// the Json<T> extractor with a 422.
[[= http::post("/json")]]
auto json_round_trip(Query<Reorder> q, Json<json::Value> doc) -> Json<json::Value> {
  return Json{reorder(doc.value, q->k)};
}

auto load_dataset() -> Dataset {
  const char* path = std::getenv("DATASET_PATH");
  std::ifstream in(path ? path : "/data/dataset.json");
  std::string text{std::istreambuf_iterator<char>(in), {}};
  return {json::from_string<std::vector<Item>>(text).value_or(std::vector<Item>{})};
}

}  // namespace arena

namespace benchmark_service {

struct SumRequest {
  std::int32_t a = 0;
  std::int32_t b = 0;
};

struct SumReply {
  std::int32_t result = 0;
};

// Mounted as the benchmark package's BenchmarkService, so this is
// POST /benchmark.BenchmarkService/GetSum.
[[= grpc::rpc]]
auto get_sum(SumRequest req) -> SumReply { return {req.a + req.b}; }

}  // namespace benchmark_service

auto main() -> int {
  auto cfg = Config::from_env({.server = {.port = 8080}});
  // The JSON round trip sends objects of 2,000 keys; the default caps one at 1,024.
  cfg.json.max_object_members = 65'536;
  return build(std::move(cfg))
      .manage(arena::load_dataset())
      .mount("/", reflect_routes<^^arena>())
      .mount("benchmark", reflect_routes<^^benchmark_service>(), Mode::Grpc)
      .launch({.h2_prior_knowledge = true});
}
