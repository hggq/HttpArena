//! The HttpArena entry for Corten (https://www.http-arena.com).
//!
//! Requests use Corten's typed routes, `Json` bodies and responses and per-request compression.
//! All routes keep Corten's default stages. The entry uses Tokio for waits and to bind
//! the separate TLS listeners, and rustls for TLS.
use std::io;
use std::net::{Ipv4Addr, Ipv6Addr, SocketAddr};
use std::sync::{Arc, LazyLock};
use std::time::Duration;

use corten::answer::{Answer, AnyAnswer, AnyInputs, Format, NotAFeed};
use corten::http::{Bytes, HeaderMap, IntoResponse, Response, header};
use corten::prelude::*;
use corten::{Media, ToJson};
use serde::Deserialize;
use serde_json::Value;

/// One item of /data/dataset.json.
#[derive(Deserialize)]
struct DatasetItem {
    id: i64,
    name: String,
    category: String,
    price: i64,
    quantity: i64,
    active: bool,
    tags: Vec<String>,
    rating: Rating,
}

#[derive(Deserialize, ToJson, Clone, Copy)]
struct Rating {
    score: i64,
    count: i64,
}

/// One item of the /json response: the dataset item and its total.
#[derive(ToJson)]
struct Item<'a> {
    id: i64,
    name: &'a str,
    category: &'a str,
    price: i64,
    quantity: i64,
    active: bool,
    tags: &'a [String],
    rating: Rating,
    total: i64,
}

#[derive(ToJson)]
struct Items<'a> {
    items: Vec<Item<'a>>,
    count: usize,
}

/// The dataset HttpArena mounts, read once.
static DATASET: LazyLock<Vec<DatasetItem>> = LazyLock::new(|| {
    let data = std::fs::read_to_string("/data/dataset.json").unwrap_or_default();
    serde_json::from_str(&data).unwrap_or_default()
});

#[corten::routes(api = Root)]
mod url {
    #[route("/")]
    pub struct Root;

    #[route("/baseline11", get = baseline_get, post = baseline)]
    pub struct Baseline {
        pub a: Option<i64>,
        pub b: Option<i64>,
    }

    #[route("/delay/{ms}", get = delay)]
    pub struct Delay {
        pub ms: u64,
    }

    #[route("/json/{count}", get = json)]
    pub struct JsonItems {
        pub count: usize,
        pub m: Option<i64>,
    }

    #[route("/json", post = json_document)]
    pub struct JsonDocument {
        pub k: usize,
    }

    #[route("/echo", post = echo)]
    pub struct Echo;

    #[route("/spec", get = spec, post = echo, options = spec_options)]
    pub struct Spec;

    #[route("/spec/headers", get = spec_headers, post = spec_headers)]
    pub struct SpecHeaders;
}

/// baseline, limited-conn and the latency tests, GET: the sum of the query values. A GET sends
/// no body, so this handler takes none and skips reading one.
async fn baseline_get(Params(at): Params<url::Baseline>) -> String {
    (at.a.unwrap_or(0) + at.b.unwrap_or(0)).to_string()
}

/// The same tests, POST: the sum of the query values plus the number in the body.
async fn baseline(Params(at): Params<url::Baseline>, body: String) -> String {
    let number = body.trim().parse::<i64>().unwrap_or(0);
    (at.a.unwrap_or(0) + at.b.unwrap_or(0) + number).to_string()
}

/// async: wait as long as the path says without holding a thread.
async fn delay(Params(at): Params<url::Delay>) -> String {
    if at.ms > 0 {
        tokio::time::sleep(Duration::from_millis(at.ms)).await;
    }
    at.ms.to_string()
}

/// json-comp and json-tls: the first `count` items of the dataset, each with its total.
async fn json(Params(at): Params<url::JsonItems>) -> Json<Items<'static>> {
    let count = at.count.min(DATASET.len());
    let m = at.m.unwrap_or(1);
    let items = DATASET[..count]
        .iter()
        .map(|item| Item {
            id: item.id,
            name: &item.name,
            category: &item.category,
            price: item.price,
            quantity: item.quantity,
            active: item.active,
            tags: &item.tags,
            rating: item.rating,
            total: item.price * item.quantity * m,
        })
        .collect();
    Json(Items { items, count })
}

/// json: the posted document with every array in it reordered by `k`.
async fn json_document(Params(at): Params<url::JsonDocument>, Json(mut document): Json<Value>) -> Json<Value> {
    reorder(&mut document, at.k);
    Json(document)
}

/// Reverse every array, at every depth, then rotate it right by `k` modulo its length.
/// serde_json reads at most 128 levels, so this goes no deeper.
fn reorder(value: &mut Value, k: usize) {
    match value {
        Value::Array(items) => {
            items.reverse();
            if let Some(places) = k.checked_rem(items.len()) {
                items.rotate_right(places);
            }
            items.iter_mut().for_each(|item| reorder(item, k));
        }
        Value::Object(members) => members.values_mut().for_each(|member| reorder(member, k)),
        // serde_json reads the integer `-0` as the double -0.0 and would write `-0.0`. No
        // fraction in a document is whole, so a zero double was sent as an integer.
        Value::Number(number) if number.is_f64() && number.as_f64() == Some(0.0) => *value = Value::from(0),
        _ => {}
    }
}

/// 8gbit and protocol compliance: the body back as it came.
async fn echo(body: Bytes) -> Media {
    Media::new("application/octet-stream", body)
}

async fn spec() -> &'static str {
    "spec ok"
}

struct SpecOptions;

impl IntoResponse for SpecOptions {
    fn into_response(self) -> Response {
        [(header::ALLOW, "GET, HEAD, POST, OPTIONS")].into_response()
    }
}

impl Answer for SpecOptions {
    const FORMAT: Format = Format::Html;
    type Inputs = AnyInputs;
    type Rows = NotAFeed;
    type Kind = AnyAnswer;
}

async fn spec_options(_: Bytes) -> SpecOptions {
    SpecOptions
}

async fn spec_headers(headers: HeaderMap, _: Bytes) -> Media {
    let mut body = Vec::new();
    for (name, value) in &headers {
        body.extend_from_slice(name.as_str().as_bytes());
        body.extend_from_slice(b": ");
        body.extend_from_slice(value.as_bytes());
        body.push(b'\n');
    }
    Media::new("text/plain", body)
}

fn app() -> App {
    App::new(Routes::new()).api(url::api).per_core()
}

/// The certificate HttpArena mounts for the profiles over TLS, when it is there.
fn tls() -> Option<tokio_rustls::TlsAcceptor> {
    use rustls::pki_types::{CertificateDer, PrivateKeyDer, pem::PemObject};
    let certs = CertificateDer::pem_file_iter("/certs/server.crt").ok()?.collect::<Result<Vec<_>, _>>().ok()?;
    let key = PrivateKeyDer::from_pem_file("/certs/server.key").ok()?;
    let mut config = rustls::ServerConfig::builder().with_no_client_auth().with_single_cert(certs, key).ok()?;
    config.alpn_protocols = vec![b"http/1.1".to_vec()];
    Some(tokio_rustls::TlsAcceptor::from(Arc::new(config)))
}

/// Reproduce `corten::listeners(8081)` without reading `PORT`: the profiling copy is given
/// `PORT` for HTTP, and reusing it for TLS would bind the same port twice.
async fn tls_listeners() -> io::Result<Vec<tokio::net::TcpListener>> {
    const PORT: u16 = 8081;
    fn listen(addr: SocketAddr) -> io::Result<tokio::net::TcpListener> {
        let socket = if addr.is_ipv4() { tokio::net::TcpSocket::new_v4()? } else { tokio::net::TcpSocket::new_v6()? };
        #[cfg(unix)]
        socket.set_reuseaddr(true)?;
        socket.bind(addr)?;
        socket.listen(511)
    }

    if let Ok(host) = std::env::var("HOST") {
        let mut last = io::Error::new(io::ErrorKind::InvalidInput, format!("HOST {host} resolves to no address"));
        for addr in tokio::net::lookup_host((host.as_str(), PORT)).await? {
            match listen(addr) {
                Ok(listener) => return Ok(vec![listener]),
                Err(error) => last = error,
            }
        }
        return Err(last);
    }

    let mut listeners = vec![listen(SocketAddr::from((Ipv4Addr::LOCALHOST, PORT)))?];
    match listen(SocketAddr::from((Ipv6Addr::LOCALHOST, PORT))) {
        Ok(listener) => listeners.push(listener),
        Err(error) if error.kind() == io::ErrorKind::AddrInUse => return Err(error),
        Err(_) => {} // IPv4 is enough on systems without IPv6.
    }
    Ok(listeners)
}

/// HTTP uses PORT (8080 by default); the same app serves TLS on 8081.
#[tokio::main]
async fn main() -> io::Result<()> {
    LazyLock::force(&DATASET);
    let plain = corten::serve_on(corten::listeners(8080).await?, app());
    let Some(acceptor) = tls() else {
        return plain.await;
    };
    let secure = corten::serve_wrapped(tls_listeners().await?, move |tcp| acceptor.accept(tcp), app());
    tokio::try_join!(plain, secure).map(|_| ())
}
