//! The HttpArena entry for Corten (https://www.http-arena.com).
//!
//! Requests use Corten's typed routes, `Json` responses and per-request compression.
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

    #[route("/baseline11", get = baseline, post = baseline)]
    pub struct Baseline {
        pub a: Option<i64>,
        pub b: Option<i64>,
    }

    #[route("/pipeline", get = pipeline)]
    pub struct Pipeline;

    #[route("/delay/{ms}", get = delay)]
    pub struct Delay {
        pub ms: u64,
    }

    #[route("/json/{count}", get = json)]
    pub struct JsonItems {
        pub count: usize,
        pub m: Option<i64>,
    }

    #[route("/echo", post = echo)]
    pub struct Echo;

    #[route("/spec", get = spec, post = echo, options = spec_options)]
    pub struct Spec;

    #[route("/spec/headers", get = spec_headers, post = spec_headers)]
    pub struct SpecHeaders;
}

/// baseline, limited-conn and the latency tests: the sum of the query values, plus the number
/// in the body when there is one.
async fn baseline(Params(at): Params<url::Baseline>, body: String) -> String {
    let number = body.trim().parse::<i64>().unwrap_or(0);
    (at.a.unwrap_or(0) + at.b.unwrap_or(0) + number).to_string()
}

async fn pipeline() -> &'static str {
    "ok"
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
    App::new(Routes::new()).api(url::api)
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
