#include "httppeer.h"
#include "orm_query.h"
#include "func.h"
#include "types/arena_json.h"
#include "json_reflect_headers.h"

#include <algorithm>
#include <array>
#include <charconv>
#include <cstdint>
#include <memory>
#include <mutex>
#include <string>
#include <string_view>
#include <variant>
#include <vector>

namespace
{
    const std::string PG_DB_TAG = "pg";

    // SQL 是固定文本：提到文件级静态，避免每请求构造超 SSO 的 std::string（堆分配）。
    // prepared 缓存按 SQL 文本哈希，静态串内容不变，缓存键同样稳定。
    const std::string SQL_ITEMS_BY_PRICE =
        "SELECT id,name,category,price,quantity,active,tags,rating_score,rating_count "
        "FROM items WHERE price BETWEEN $1 AND $2 LIMIT $3";
    const std::string SQL_FORTUNES = "SELECT id,message FROM fortune";

    // 只缓存线程私有的 tag 解析结果；不缓存 db_conn，也不缓存其中的查询连接。
    // 每个协程帧仍创建独立的 db_conn，per_ioc_thread_num=2 时不存在共享请求状态。
    struct pg_db_binding
    {
        std::string dbtag;
        std::shared_ptr<orm::orm_conn_pool> conn_obj;
        orm::DB_TYPE db_type = orm::DB_TYPE::POSTGRESQL;
        bool ready = false;
    };

    void bind_cached_pg(orm::db_conn &link)
    {
        thread_local pg_db_binding binding;
        if (binding.ready)
        {
            link.dbtag   = binding.dbtag;
            link.conn_obj = binding.conn_obj;
            link.db_type  = binding.db_type;
            return;
        }

        link.select_db(PG_DB_TAG);
        if (link.conn_obj && link.db_type == orm::DB_TYPE::POSTGRESQL)
        {
            binding.dbtag    = link.dbtag;
            binding.conn_obj = link.conn_obj;
            binding.db_type  = link.db_type;
            binding.ready    = true;
        }
    }

    std::unique_ptr<orm::db_conn> make_pg_conn()
    {
        auto link = std::make_unique<orm::db_conn>();
        bind_cached_pg(*link);
        return link;
    }

    // 行视图：message 指向结果集缓冲区，排序和渲染期间不拷贝。
    struct fortune_view
    {
        long long id = 0;
        std::string_view message;
    };

    void respond_db_error(const std::shared_ptr<http::httppeer> &peer, std::string_view message)
    {
        peer->type("text/plain; charset=utf-8");
        peer->status(503);
        peer->output = std::string(message);
    }

    class params_pool
    {
      public:
        std::vector<http::obj_val> &acquire()
        {
            std::lock_guard lock(mutex_);
            if (free_.empty())
            {
                all_.push_back(std::make_unique<std::vector<http::obj_val>>());
                free_.push_back(all_.back().get());
            }
            std::vector<http::obj_val> *p = free_.back();
            free_.pop_back();
            return *p;
        }
        void release(std::vector<http::obj_val> &v) noexcept
        {
            v.clear();
            std::lock_guard lock(mutex_);
            free_.push_back(&v);
        }

      private:
        std::mutex mutex_;
        std::vector<std::unique_ptr<std::vector<http::obj_val>>> all_;
        std::vector<std::vector<http::obj_val> *> free_;
    };

    params_pool &request_params()
    {
        static params_pool pool;
        return pool;
    }

    class params_guard
    {
      public:
        // 成员声明顺序与初始化顺序一致（params 在前），避免 -Wreorder。
        explicit params_guard(params_pool &pool) : params(pool.acquire()), pool_(pool) {}
        ~params_guard() { pool_.release(params); }
        params_guard(const params_guard &)            = delete;
        params_guard &operator=(const params_guard &) = delete;

        std::vector<http::obj_val> &params;

      private:
        params_pool &pool_;
    };

    void render_fortunes(std::string &out, std::vector<fortune_view> &rows)
    {
        rows.push_back(fortune_view{0, "Additional fortune added at request time."});
        std::sort(rows.begin(), rows.end(), [](const fortune_view &a, const fortune_view &b) {
            return a.message < b.message;  // byte-ordinal, same as std::string::compare
        });

        out.clear();
        out.reserve(rows.size() * 140 + 256);
        out += "<!DOCTYPE html><html><head><meta charset=\"utf-8\"><title>Fortunes</title></head>";
        out += "<body><table><tr><th>id</th><th>message</th></tr>";
        for (const fortune_view &r : rows)
        {
            out += "<tr><td>";
            out += std::to_string(r.id);
            out += "</td><td>";
            http::html_escape(out, r.message);
            out += "</td></tr>";
        }
        out += "</table></body></html>";
    }
}  // namespace

namespace http
{
//@urlpath(null,async-db)
asio::awaitable<std::string> async_db(std::shared_ptr<httppeer> peer)
{
    peer->type("application/json");

    const obj_val &g = peer->get;
    const long long min_price = g["min"].is_null() ? 10 : g["min"].to_int();
    const long long max_price = g["max"].is_null() ? 50 : g["max"].to_int();
    long long limit           = g["limit"].is_null() ? 50 : g["limit"].to_int();
    if (limit < 1) limit = 1;
    if (limit > 50) limit = 50;

    const std::string &sql = SQL_ITEMS_BY_PRICE;
    params_guard leased_params(request_params());
    std::vector<http::obj_val> &params = leased_params.params;
    params.emplace_back(min_price);
    params.emplace_back(max_price);
    params.emplace_back(limit);

    try
    {
        auto link = make_pg_conn();
        orm::pg_wire_result rs;
        orm::pg_prepared_weak_ptr used;

        co_await link->async_query_prepared_wire_all(sql, params, {}, rs, used);
        if (link->iserror || !link->error_msg.empty())
        {
            respond_db_error(peer, "database query failed");
            co_return "";
        }

        constexpr int kColumnCount = 9;
        static constexpr const char *expect[kColumnCount] = {
            "id", "name", "category", "price", "quantity",
            "active", "tags", "rating_score", "rating_count"};
        static constexpr std::array<std::uint32_t, kColumnCount> oids = {
            23, 25, 25, 23, 23, 16, 3802, 23, 23};
        static constexpr std::array<bool, kColumnCount> binary_capable = {
            true, false, false, true, true, true, false, true, true};
        if (rs.col_names.size() != static_cast<std::size_t>(kColumnCount) ||
            rs.col_oids.size() != static_cast<std::size_t>(kColumnCount) ||
            rs.col_formats.size() != static_cast<std::size_t>(kColumnCount))
        {
            respond_db_error(peer, "database query failed: schema");
            co_return "";
        }
        for (int i = 0; i < kColumnCount; ++i)
        {
            const std::size_t col = static_cast<std::size_t>(i);
            const std::uint16_t format = rs.col_formats[col];
            if (rs.col_names[col] != expect[i] || rs.col_oids[col] != oids[col] ||
                (format != 0 && (!binary_capable[col] || format != 1)))
            {
                respond_db_error(peer, "database query failed: schema");
                co_return "";
            }
        }

        http::arena_response_t resp;
        std::vector<orm::col_value_variant> values;
        std::vector<std::string> date_backing;
        resp.items.reserve(rs.row_count());
        for (std::size_t i = 0; i < rs.row_count(); ++i)
        {
            if (!rs.decode_row(i, values, date_backing))
            {
                respond_db_error(peer, "database query failed: row payload");
                co_return "";
            }
            http::arena_item_t item;
            item.id       = static_cast<int>(std::get<std::int64_t>(values[0]));
            item.name     = std::string(std::get<std::string_view>(values[1]));
            item.category = std::string(std::get<std::string_view>(values[2]));
            item.price    = static_cast<int>(std::get<std::int64_t>(values[3]));
            item.quantity = static_cast<int>(std::get<std::int64_t>(values[4]));
            item.active   = std::get<std::int64_t>(values[5]) != 0;
            // jsonb tags column: parse the JSON array text, convert each element to string.
            const std::string_view tags_sv = std::get<std::string_view>(values[6]);
            if (!tags_sv.empty())
            {
                http::obj_val tags_obj;
                tags_obj.from_json(std::string(tags_sv));
                if (tags_obj.is_array())
                {
                    for (const auto &elem : tags_obj.as_array())
                    {
                        item.tags.push_back(elem.to_string());
                    }
                }
            }
            item.rating.score = static_cast<int>(std::get<std::int64_t>(values[7]));
            item.rating.count = static_cast<int>(std::get<std::int64_t>(values[8]));
            // total = price * quantity * m; TFB async-db does NOT have the m param
            // (it's only /json that accepts multiplier). Leave total at 0.
            item.total = item.price * item.quantity;
            resp.items.push_back(std::move(item));
        }
        resp.count = static_cast<int>(resp.items.size());
        peer->output = http::json_encode(resp);
    }
    catch (const std::exception &)
    {
        respond_db_error(peer, "database query failed");
        co_return "";
    }

    co_return "";
}

//@urlpath(null,fortunes)
asio::awaitable<std::string> fortunes(std::shared_ptr<httppeer> peer)
{
    peer->type("text/html; charset=utf-8");

    // 整取：co_await 返回时连接已归还；排序和 HTML 渲染只读结果集缓冲区，
    // message 不再逐行拷贝。reserve(row_count + 1) 给下面追加的运行时行留位。
    try
    {
        auto link = make_pg_conn();
        orm::pg_wire_result rs;
        orm::pg_prepared_weak_ptr used;

        co_await link->async_query_prepared_wire_all(SQL_FORTUNES, {}, {}, rs, used);
        if (link->iserror || !link->error_msg.empty())
        {
            respond_db_error(peer, "database query failed");
            co_return "";
        }
        static constexpr std::array<std::uint32_t, 2> oids = {23, 25};
        if (rs.col_names.size() != 2 || rs.col_oids.size() != 2 || rs.col_formats.size() != 2 ||
            rs.col_names[0] != "id" || rs.col_names[1] != "message" ||
            !std::equal(rs.col_oids.begin(), rs.col_oids.end(), oids.begin()) ||
            (rs.col_formats[0] != 0 && rs.col_formats[0] != 1) || rs.col_formats[1] != 0 ||
            rs.row_count() == 0)
        {
            respond_db_error(peer, "database query failed: schema or empty fortune");
            co_return "";
        }

        thread_local std::vector<fortune_view> rows;
        rows.clear();
        rows.reserve(rs.row_count() + 1);
        std::vector<orm::col_value_variant> values;
        std::vector<std::string> date_backing;
        for (std::size_t i = 0; i < rs.row_count(); ++i)
        {
            if (!rs.decode_row(i, values, date_backing))
            {
                respond_db_error(peer, "database query failed: fortune row payload");
                co_return "";
            }
            const std::int64_t id = std::get<std::int64_t>(values[0]);
            rows.push_back(fortune_view{id, std::get<std::string_view>(values[1])});
        }
        render_fortunes(peer->output, rows);
    }
    catch (const std::exception &)
    {
        respond_db_error(peer, "database query failed");
        co_return "";
    }
    co_return "";
}
}  // namespace http
