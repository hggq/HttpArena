//! `/async-db` and `/fortunes`: the queries of `queries/arena.sql`, which cornucopia generates into the `db` crate, a
//! deadpool pool per runtime, and an Askama template.

use std::cell::OnceCell;
use std::fmt;
use std::sync::OnceLock;

use askama::Template;
use askama::filters::Escaper;
use db::queries::arena;
use deadpool_postgres::tokio_postgres::{Config, NoTls};
use deadpool_postgres::{Manager, ManagerConfig, Pool, RecyclingMethod};

use crate::types;

/// Where the database is and how many connections each runtime's pool holds. `None` without `DATABASE_URL`.
static SETTINGS: OnceLock<Option<(Config, usize)>> = OnceLock::new();

/// Reads `DATABASE_URL` and `DATABASE_MAX_CONN` (default 256), split between `workers` runtimes.
///
/// # Panics
/// Either is set and does not parse: the server stops before it serves.
pub fn configure(workers: usize) {
    let url = std::env::var("DATABASE_URL").ok().map(|text| {
        text.parse::<Config>().unwrap_or_else(|e| panic!("DATABASE_URL is not a Postgres URL: {e}"))
    });
    let max_conn = match std::env::var("DATABASE_MAX_CONN") {
        Ok(text) => text.parse::<usize>().unwrap_or_else(|e| panic!("DATABASE_MAX_CONN `{text}` is not a count: {e}")),
        Err(_) => 256,
    };
    SETTINGS.get_or_init(|| url.map(|url| (url, (max_conn / workers).max(1))));
}

thread_local! {
    /// The pool of this runtime: a query never leaves the thread that serves its request.
    static POOL: OnceCell<Option<Pool>> = const { OnceCell::new() };
}

/// This runtime's pool, which holds its share of `DATABASE_MAX_CONN`. `None` without `DATABASE_URL`.
fn pool() -> Option<Pool> {
    POOL.with(|pool| pool.get_or_init(open).clone())
}

fn open() -> Option<Pool> {
    let (url, size) = SETTINGS.get()?.as_ref()?;
    let config = ManagerConfig { recycling_method: RecyclingMethod::Fast };
    let manager = Manager::from_config(url.clone(), NoTls, config);
    Pool::builder(manager).max_size(*size).build().ok()
}

/// Items with a price in `min..=max`, at most `limit`. `None` without a database or on a database error.
pub async fn items(min: i32, max: i32, limit: i64) -> Option<types::DatabaseResponse> {
    let client = pool()?.get().await.ok()?;
    let rows = arena::items_by_price().bind(&client, &min, &max, &limit).all().await.ok()?;
    let items: Vec<_> = rows
        .into_iter()
        .map(|r| types::Item {
            id: r.id,
            name: r.name,
            category: r.category,
            price: r.price,
            quantity: r.quantity,
            active: r.active,
            tags: r.tags.0,
            rating: types::Rating { score: r.rating_score, count: r.rating_count },
        })
        .collect();
    let count = i32::try_from(items.len()).unwrap_or(i32::MAX);
    Some(types::DatabaseResponse::new(items, count))
}

/// HTML escaper with named entities, registered in `askama.toml`.
#[derive(Copy, Clone)]
pub struct NamedHtml;

impl Escaper for NamedHtml {
    fn write_escaped_str<W: fmt::Write>(&self, mut dest: W, s: &str) -> fmt::Result {
        let mut last = 0;
        for (i, b) in s.bytes().enumerate() {
            let entity = match b {
                b'<' => "&lt;",
                b'>' => "&gt;",
                b'&' => "&amp;",
                b'"' => "&quot;",
                b'\'' => "&#39;",
                _ => continue,
            };
            dest.write_str(&s[last..i])?;
            dest.write_str(entity)?;
            last = i + 1;
        }
        dest.write_str(&s[last..])
    }
}

struct Fortune {
    id: i32,
    message: String,
}

#[derive(Template)]
#[template(path = "fortunes.html")]
struct Page<'a> {
    fortunes: &'a [Fortune],
}

/// The fortunes and one added at request time, sorted by message and rendered. `None` without a database.
pub async fn fortunes() -> Option<String> {
    let client = pool()?.get().await.ok()?;
    let rows = arena::fortunes().bind(&client).all().await.ok()?;
    let mut fortunes: Vec<_> = rows.into_iter().map(|r| Fortune { id: r.id, message: r.message }).collect();
    fortunes.push(Fortune { id: 0, message: "Additional fortune added at request time.".to_owned() });
    fortunes.sort_unstable_by(|a, b| a.message.cmp(&b.message));
    let mut page = String::with_capacity(32 * 1024);
    Page { fortunes: &fortunes }.render_into(&mut page).ok()?;
    Some(page)
}
