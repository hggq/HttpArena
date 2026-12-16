//! The `HttpArena` endpoints served by a Honig server: one tokio runtime per core, each with its own `SO_REUSEPORT`
//! listeners. hyper serves HTTP/1.1 on 8080 and over TLS on 8081, HTTP/2 in cleartext on 8082 and over TLS on 8443.
//! With `HONIG_API=gateway` it serves the production stack's API on 8080 only.

use std::net::SocketAddr;
use std::sync::Arc;

use honig::{ApiError, Rejection};
use hyper_util::rt::{TokioExecutor, TokioIo};
use hyper_util::service::TowerToHyperService;
use socket2::{Domain, Protocol, Socket, Type};
use tokio_rustls::TlsAcceptor;
use tower_http::compression::CompressionLayer;
use tower_http::compression::predicate::{DefaultPredicate, NotForContentType, Predicate};

mod api;
mod gateway;
mod stack;
mod store;

use api::{operations as ops, types};

struct Arena {
    dataset: Vec<types::Item>,
}

fn load_dataset<T: serde::de::DeserializeOwned>() -> Vec<T> {
    let path = std::env::var("DATASET_PATH").unwrap_or_else(|_| "/data/dataset.json".to_string());
    let text = std::fs::read_to_string(&path).unwrap_or_else(|e| panic!("cannot read the dataset {path}: {e}"));
    serde_json::from_str(&text).unwrap_or_else(|e| panic!("the dataset {path} does not decode: {e}"))
}

impl api::Api for Arc<Arena> {
    async fn async_db_get(
        &self,
        req: ops::async_db_get::HandlerRequest,
    ) -> Result<ops::async_db_get::Response, ApiError> {
        let limit = i64::from(req.params.limit.get());
        let items = store::items(req.params.min, req.params.max, limit).await.ok_or_else(store::database_failed)?;
        Ok(ops::async_db_get::Response::Ok(items))
    }

    async fn fortunes_get(
        &self,
        _: ops::fortunes_get::HandlerRequest,
    ) -> Result<ops::fortunes_get::Response, ApiError> {
        let page = store::fortunes().await.ok_or_else(store::database_failed)?;
        Ok(ops::fortunes_get::Response::Ok(page))
    }

    async fn baseline_get(
        &self,
        req: ops::baseline_get::HandlerRequest,
    ) -> Result<ops::baseline_get::Response, ApiError> {
        Ok(ops::baseline_get::Response::Ok((req.params.a + req.params.b).to_string()))
    }

    async fn baseline_post(
        &self,
        req: ops::baseline_post::HandlerRequest,
    ) -> Result<ops::baseline_post::Response, ApiError> {
        let Ok(body) = req.params.body.trim().parse::<i32>() else {
            return Err(Rejection::invalid("/body", "is not an integer").into());
        };
        Ok(ops::baseline_post::Response::Ok((req.params.a + req.params.b + body).to_string()))
    }

    async fn baseline2_get(
        &self,
        req: ops::baseline2_get::HandlerRequest,
    ) -> Result<ops::baseline2_get::Response, ApiError> {
        Ok(ops::baseline2_get::Response::Ok((req.params.a + req.params.b).to_string()))
    }

    async fn delay_get(&self, req: ops::delay_get::HandlerRequest) -> Result<ops::delay_get::Response, ApiError> {
        let ms = req.params.ms.get();
        tokio::time::sleep(std::time::Duration::from_millis(u64::from(ms.unsigned_abs()))).await;
        Ok(ops::delay_get::Response::Ok(ms.to_string()))
    }

    async fn echo_post(&self, req: ops::echo_post::HandlerRequest) -> Result<ops::echo_post::Response, ApiError> {
        Ok(ops::echo_post::Response::Ok(req.params.body.unwrap_or_default()))
    }

    async fn static_get(&self, req: ops::static_get::HandlerRequest) -> Result<ops::static_get::Response, ApiError> {
        let name = req.params.filename.as_str();
        let path = format!("{STATIC_DIR}/{name}");
        let content_type = media_type(name);
        let accepted = req.params.accept_encoding.as_deref().unwrap_or_default();
        for (encoding, suffix) in
            [(types::StaticGetOkContentEncoding::Br, "br"), (types::StaticGetOkContentEncoding::Gzip, "gz")]
        {
            if accepts(accepted, encoding.as_str())
                && let Ok(bytes) = tokio::fs::read(format!("{path}.{suffix}")).await
            {
                return Ok(ops::static_get::Response::ok(
                    honig::Blob::from(bytes).with_content_type(content_type),
                    Some(encoding),
                ));
            }
        }
        match tokio::fs::read(&path).await {
            Ok(bytes) => {
                Ok(ops::static_get::Response::ok(honig::Blob::from(bytes).with_content_type(content_type), None))
            }
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(ops::static_get::Response::NotFound),
            Err(e) => Err(e.into()),
        }
    }

    async fn json_get(&self, req: ops::json_get::HandlerRequest) -> Result<ops::json_get::Response, ApiError> {
        let count = req.params.count.get();
        let m = i64::from(req.params.m);
        let items = self
            .dataset
            .iter()
            .take(count.unsigned_abs() as usize)
            .map(|item| {
                types::ProcessedItem::builder()
                    .id(item.id)
                    .name(item.name.clone())
                    .category(item.category.clone())
                    .price(item.price)
                    .quantity(item.quantity)
                    .active(item.active)
                    .tags(item.tags.clone())
                    .rating(item.rating.clone())
                    .total(i64::from(item.price) * i64::from(item.quantity) * m)
                    .build()
            })
            .collect();
        // CompressionLayer sets `Content-Encoding` when it compresses.
        Ok(ops::json_get::Response::Ok { body: types::JsonResponse::new(items, count), content_encoding: None })
    }

    async fn json_post(&self, req: ops::json_post::HandlerRequest) -> Result<ops::json_post::Response, ApiError> {
        let k = req.params.k.get().unsigned_abs() as usize;
        let mut body = req.params.body;
        match &mut body {
            types::JsonDocument::Object(members) => members.values_mut().for_each(|value| reorder(value, k)),
            types::JsonDocument::Array(items) => reorder_items(items, k),
        }
        Ok(ops::json_post::Response::Ok(body))
    }

    async fn parse_post(&self, _: ops::parse_post::HandlerRequest) -> Result<ops::parse_post::Response, ApiError> {
        Ok(ops::parse_post::Response::Ok)
    }

    async fn spec_get(&self, _: ops::spec_get::HandlerRequest) -> Result<ops::spec_get::Response, ApiError> {
        Ok(ops::spec_get::Response::Ok(types::SpecGetOk::from_static("spec ok").expect("spec ok is 7 characters")))
    }

    async fn spec_head(&self, _: ops::spec_head::HandlerRequest) -> Result<ops::spec_head::Response, ApiError> {
        Ok(ops::spec_head::Response::Ok)
    }

    async fn spec_options(
        &self,
        _: ops::spec_options::HandlerRequest,
    ) -> Result<ops::spec_options::Response, ApiError> {
        Ok(ops::spec_options::Response::ok(Some("GET, HEAD, POST, OPTIONS".to_owned())))
    }

    async fn spec_post(&self, req: ops::spec_post::HandlerRequest) -> Result<ops::spec_post::Response, ApiError> {
        let body = match req.params.body {
            Some(ops::spec_post::Body::OctetStream(blob) | ops::spec_post::Body::Any(blob)) => blob,
            None => honig::Blob::default(),
        };
        let body = body.buffered().await?;
        Ok(ops::spec_post::Response::Ok(body))
    }

    async fn spec_headers_get(
        &self,
        req: ops::spec_headers_get::HandlerRequest,
    ) -> Result<ops::spec_headers_get::Response, ApiError> {
        Ok(ops::spec_headers_get::Response::Ok(header_lines(req.context.headers())))
    }

    async fn spec_headers_post(
        &self,
        req: ops::spec_headers_post::HandlerRequest,
    ) -> Result<ops::spec_headers_post::Response, ApiError> {
        Ok(ops::spec_headers_post::Response::Ok(header_lines(req.context.headers())))
    }
}

/// Reorders every array in `value` by `k`.
fn reorder(value: &mut serde_json::Value, k: usize) {
    match value {
        serde_json::Value::Array(items) => reorder_items(items, k),
        serde_json::Value::Object(members) => {
            for value in members.values_mut() {
                reorder(value, k);
            }
        }
        _ => {}
    }
}

/// Reverses `items`, rotates them right by `k` places, and reorders the arrays inside them.
fn reorder_items(items: &mut [serde_json::Value], k: usize) {
    for value in items.iter_mut() {
        reorder(value, k);
    }
    items.reverse();
    if !items.is_empty() {
        items.rotate_right(k % items.len());
    }
}

/// The directory of `/static/{filename}`, read on every request so a changed file is served at once.
const STATIC_DIR: &str = "/data/static";

/// The `Content-Type` of a file under [`STATIC_DIR`], by its extension.
fn media_type(name: &str) -> &'static str {
    match name.rsplit('.').next() {
        Some("css") => "text/css",
        Some("js") => "application/javascript",
        Some("html") => "text/html",
        Some("json") => "application/json",
        Some("svg") => "image/svg+xml",
        Some("webp") => "image/webp",
        Some("woff2") => "font/woff2",
        _ => "application/octet-stream",
    }
}

/// Whether `accept_encoding` lists `coding` with a weight above 0.
fn accepts(accept_encoding: &str, coding: &str) -> bool {
    accept_encoding.split(',').any(|entry| {
        let mut parts = entry.split(';').map(str::trim);
        parts.next().is_some_and(|name| name.eq_ignore_ascii_case(coding))
            && parts.all(|param| param.strip_prefix("q=").is_none_or(|q| q.parse::<f32>().is_ok_and(|q| q > 0.0)))
    })
}

fn header_lines(headers: &honig::http::HeaderMap) -> String {
    let mut lines = String::new();
    for (name, value) in headers {
        lines.push_str(name.as_str());
        lines.push_str(": ");
        lines.push_str(&String::from_utf8_lossy(value.as_bytes()));
        lines.push('\n');
    }
    lines
}

fn reuseport_listener(addr: SocketAddr) -> std::net::TcpListener {
    let sock = Socket::new(Domain::IPV6, Type::STREAM, Some(Protocol::TCP)).unwrap();
    sock.set_only_v6(false).unwrap();
    sock.set_reuse_port(true).unwrap();
    sock.set_nonblocking(true).unwrap();
    sock.set_tcp_nodelay(true).unwrap();
    // A client that stops reading leaves at most 16 KiB unsent in the kernel; the write then waits and times out.
    sock.set_tcp_notsent_lowat(16 * 1024).unwrap();
    sock.bind(&addr.into()).unwrap();
    sock.listen(4096).unwrap();
    sock.into()
}

/// The TLS settings with the harness's certificate and `alpn`, or `None` when the harness mounts no certificate.
fn tls_config(alpn: &[u8]) -> Option<rustls::ServerConfig> {
    use rustls::pki_types::pem::PemObject;
    use rustls::pki_types::{CertificateDer, PrivateKeyDer};
    let certs = CertificateDer::pem_file_iter("/certs/server.crt").ok()?.collect::<Result<Vec<_>, _>>().ok()?;
    let key = PrivateKeyDer::from_pem_file("/certs/server.key").ok()?;
    let mut config = rustls::ServerConfig::builder().with_no_client_auth().with_single_cert(certs, key).ok()?;
    config.alpn_protocols = vec![alpn.to_vec()];
    // Load clients never resume a session, so a ticket would cost a handshake its encryption for nothing.
    config.send_tls13_tickets = 0;
    Some(config)
}

/// A 16 KiB read buffer per connection keeps 32,768 connections under 512 MiB; a longer head gets 431.
static HTTP1: std::sync::LazyLock<hyper::server::conn::http1::Builder> = std::sync::LazyLock::new(|| {
    let mut http1 = hyper::server::conn::http1::Builder::new();
    http1.max_buf_size(16 * 1024);
    http1
});

/// How long a write to an HTTP/1.1 client may wait for it to read before the connection closes.
const WRITE_TIMEOUT: std::time::Duration = std::time::Duration::from_secs(5);

/// Serves HTTP/1.1 on `listener`, over TLS when `tls` is set.
async fn serve_http1<S>(listener: std::net::TcpListener, tls: Option<TlsAcceptor>, service: S)
where
    S: hyper::service::HttpService<hyper::body::Incoming> + Clone + Send + 'static,
    S::Future: Send + 'static,
    S::ResBody: Send + 'static,
    <S::ResBody as http_body::Body>::Data: Send,
    <S::ResBody as http_body::Body>::Error: Into<Box<dyn std::error::Error + Send + Sync>>,
{
    let listener = tokio::net::TcpListener::from_std(listener).unwrap();
    loop {
        let socket = match listener.accept().await {
            Ok((socket, _)) => socket,
            // Such as too many open files: accept again once a connection may have closed.
            Err(_) => {
                tokio::time::sleep(std::time::Duration::from_secs(1)).await;
                continue;
            }
        };
        // A client that stops reading its responses gets closed: its unsent responses and unread requests would
        // otherwise stay in memory for as long as it keeps the connection open.
        let mut socket = tokio_io_timeout::TimeoutStream::new(socket);
        socket.set_write_timeout(Some(WRITE_TIMEOUT));
        let socket = Box::pin(socket);
        let (tls, service) = (tls.clone(), service.clone());
        tokio::spawn(async move {
            match tls {
                Some(acceptor) => {
                    let Ok(stream) = acceptor.accept(socket).await else { return };
                    let _ = HTTP1.serve_connection(TokioIo::new(stream), service).await;
                }
                None => {
                    let _ = HTTP1.serve_connection(TokioIo::new(socket), service).await;
                }
            }
        });
    }
}

/// Serves HTTP/2 on `listener`: over TLS when `tls` is set, else in cleartext with prior knowledge.
async fn serve_http2<S>(listener: std::net::TcpListener, tls: Option<TlsAcceptor>, service: S)
where
    S: hyper::service::HttpService<hyper::body::Incoming> + Clone + Send + 'static,
    S::Future: Send + 'static,
    S::ResBody: Send + 'static,
    <S::ResBody as http_body::Body>::Data: Send,
    <S::ResBody as http_body::Body>::Error: Into<Box<dyn std::error::Error + Send + Sync>>,
{
    let http2 = hyper::server::conn::http2::Builder::new(TokioExecutor::new());
    let listener = tokio::net::TcpListener::from_std(listener).unwrap();
    loop {
        let socket = match listener.accept().await {
            Ok((socket, _)) => socket,
            // Such as too many open files: accept again once a connection may have closed.
            Err(_) => {
                tokio::time::sleep(std::time::Duration::from_secs(1)).await;
                continue;
            }
        };
        let (tls, service, http2) = (tls.clone(), service.clone(), http2.clone());
        tokio::spawn(async move {
            match tls {
                Some(acceptor) => {
                    let Ok(stream) = acceptor.accept(socket).await else { return };
                    let _ = http2.serve_connection(TokioIo::new(stream), service).await;
                }
                None => {
                    let _ = http2.serve_connection(TokioIo::new(socket), service).await;
                }
            }
        });
    }
}

/// Runs `serve` on its own `current_thread` runtime on each of `workers` threads, until SIGTERM ends the process.
fn per_core<F, Fut>(workers: usize, serve: F)
where
    F: Fn() -> Fut + Send + Clone + 'static,
    Fut: Future<Output = ()>,
{
    let threads: Vec<_> = (0..workers)
        .map(|_| {
            let serve = serve.clone();
            std::thread::spawn(move || {
                // `tokio::fs` reads run on blocking threads, and each keeps its own allocator cache: a few threads keep
                // the RSS of the static profiles close to their live heap.
                let runtime =
                    tokio::runtime::Builder::new_current_thread().enable_all().max_blocking_threads(4).build().unwrap();
                runtime.block_on(serve());
            })
        })
        .collect();
    // The workers serve until the process ends: on SIGTERM it ends at once, as a stopped container should.
    let signals = tokio::runtime::Builder::new_current_thread().enable_io().build().unwrap();
    signals.block_on(async {
        let mut terminate = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate()).unwrap();
        terminate.recv().await;
    });
    drop(threads);
}

fn compression() -> CompressionLayer<impl Predicate> {
    // woff2 and webp are compressed already.
    let predicate = DefaultPredicate::new().and(NotForContentType::const_new("font/"));
    CompressionLayer::new().quality(tower_http::CompressionLevel::Precise(4)).compress_when(predicate)
}

#[global_allocator]
static GLOBAL: snmalloc_rs::SnMalloc = snmalloc_rs::SnMalloc;

fn main() {
    let workers = std::thread::available_parallelism().map_or(1, std::num::NonZero::get);
    store::configure(workers);
    let plain: SocketAddr = "[::]:8080".parse().unwrap();
    // The production stack's server answers the `gateway` module, behind the edge that terminates TLS.
    if std::env::var("HONIG_API").as_deref() == Ok("gateway") {
        let dataset = load_dataset();
        let service = tower::ServiceBuilder::new()
            .layer(compression())
            .service(gateway::Server::new(stack::Stack::new(dataset)).into_service());
        let service = TowerToHyperService::new(service);
        per_core(workers, move || serve_http1(reuseport_listener(plain), None, service.clone()));
        return;
    }
    let arena = Arc::new(Arena { dataset: load_dataset() });
    // /parse takes small documents: 64 KiB keeps 32,768 of them in memory at once.
    let server = api::Server::new(arena).max_body_bytes_for(ops::Operation::ParsePost, 64 << 10);
    let api = tower::ServiceBuilder::new().layer(compression()).service(server.into_service());
    let tls = tls_config(b"http/1.1").map(|config| TlsAcceptor::from(Arc::new(config)));
    let h2 = tls_config(b"h2").map(|config| TlsAcceptor::from(Arc::new(config)));
    per_core(workers, move || {
        let (api, tls, h2) = (api.clone(), tls.clone(), h2.clone());
        async move {
            let hyper_api = TowerToHyperService::new(api);
            if let Some(acceptor) = tls {
                tokio::spawn(serve_http1(
                    reuseport_listener("[::]:8081".parse().unwrap()),
                    Some(acceptor),
                    hyper_api.clone(),
                ));
            }
            if let Some(acceptor) = h2 {
                tokio::spawn(serve_http2(
                    reuseport_listener("[::]:8443".parse().unwrap()),
                    Some(acceptor),
                    hyper_api.clone(),
                ));
            }
            tokio::spawn(serve_http2(reuseport_listener("[::]:8082".parse().unwrap()), None, hyper_api.clone()));
            serve_http1(reuseport_listener(plain), None, hyper_api).await;
        }
    });
}
