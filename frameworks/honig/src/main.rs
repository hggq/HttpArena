//! The HttpArena endpoints served by a Honig server on hyper: one tokio runtime and one `SO_REUSEPORT` listener per
//! core, gzip, and the same over TLS on port 8081.

use std::net::SocketAddr;
use std::sync::Arc;

use honig::{ApiError, Rejection};
use socket2::{Domain, Protocol, Socket, Type};
use hyper_util::rt::TokioIo;
use hyper_util::service::TowerToHyperService;
use tower_http::compression::CompressionLayer;

mod api;
mod store;

use api::{operations as ops, types};

struct Arena {
    dataset: Vec<types::Item>,
}

fn load_dataset() -> Vec<types::Item> {
    let path = std::env::var("DATASET_PATH").unwrap_or_else(|_| "/data/dataset.json".to_string());
    let text = std::fs::read_to_string(&path).unwrap_or_else(|e| panic!("cannot read the dataset {path}: {e}"));
    serde_json::from_str(&text).unwrap_or_else(|e| panic!("the dataset {path} does not decode: {e}"))
}

/// A `500` for a request whose query failed or that came without a database.
fn database_failed() -> ApiError {
    std::io::Error::other("the database failed").into()
}

impl api::Api for Arc<Arena> {
    async fn async_db_get(&self, req: ops::async_db_get::HandlerRequest) -> Result<ops::async_db_get::Response, ApiError> {
        let limit = i64::from(req.params.limit.get());
        let items = store::items(req.params.min, req.params.max, limit).await.ok_or_else(database_failed)?;
        Ok(ops::async_db_get::Response::Ok(items))
    }

    async fn fortunes_get(&self, _: ops::fortunes_get::HandlerRequest) -> Result<ops::fortunes_get::Response, ApiError> {
        let page = store::fortunes().await.ok_or_else(database_failed)?;
        Ok(ops::fortunes_get::Response::Ok(page))
    }

    async fn pipeline_get(&self, _: ops::pipeline_get::HandlerRequest) -> Result<ops::pipeline_get::Response, ApiError> {
        Ok(ops::pipeline_get::Response::Ok("ok".to_owned()))
    }

    async fn baseline_get(&self, req: ops::baseline_get::HandlerRequest) -> Result<ops::baseline_get::Response, ApiError> {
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

    async fn delay_get(&self, req: ops::delay_get::HandlerRequest) -> Result<ops::delay_get::Response, ApiError> {
        let ms = req.params.ms.get();
        tokio::time::sleep(std::time::Duration::from_millis(ms as u64)).await;
        Ok(ops::delay_get::Response::Ok(ms.to_string()))
    }

    async fn echo_post(&self, req: ops::echo_post::HandlerRequest) -> Result<ops::echo_post::Response, ApiError> {
        Ok(ops::echo_post::Response::Ok(req.params.body.unwrap_or_default()))
    }

    async fn json_get(&self, req: ops::json_get::HandlerRequest) -> Result<ops::json_get::Response, ApiError> {
        let count = req.params.count.get();
        let m = i64::from(req.params.m);
        let items = self
            .dataset
            .iter()
            .take(count as usize)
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
}

fn reuseport_listener(addr: SocketAddr) -> std::net::TcpListener {
    let sock = Socket::new(Domain::IPV4, Type::STREAM, Some(Protocol::TCP)).unwrap();
    sock.set_reuse_address(true).unwrap();
    sock.set_reuse_port(true).unwrap();
    sock.set_nonblocking(true).unwrap();
    sock.set_nodelay(true).unwrap();
    sock.bind(&addr.into()).unwrap();
    sock.listen(4096).unwrap();
    sock.into()
}

/// The TLS settings for port 8081, or `None` when the harness mounts no certificate.
fn tls_config() -> Option<Arc<rustls::ServerConfig>> {
    use rustls::pki_types::pem::PemObject;
    use rustls::pki_types::{CertificateDer, PrivateKeyDer};
    let certs = CertificateDer::pem_file_iter("/certs/server.crt").ok()?.collect::<Result<Vec<_>, _>>().ok()?;
    let key = PrivateKeyDer::from_pem_file("/certs/server.key").ok()?;
    let mut config = rustls::ServerConfig::builder().with_no_client_auth().with_single_cert(certs, key).ok()?;
    config.alpn_protocols = vec![b"http/1.1".to_vec()];
    // Load clients never resume a session, so a ticket would cost a handshake its encryption for nothing.
    config.send_tls13_tickets = 0;
    Some(Arc::new(config))
}

#[global_allocator]
static GLOBAL: snmalloc_rs::SnMalloc = snmalloc_rs::SnMalloc;

fn main() {
    let arena = Arc::new(Arena { dataset: load_dataset() });
    let service = tower::ServiceBuilder::new()
        .layer(CompressionLayer::new().quality(tower_http::CompressionLevel::Precise(4)))
        .service(api::Server::new(arena).into_service());
    let service = TowerToHyperService::new(service);
    let workers = std::thread::available_parallelism().map(|n| n.get()).unwrap_or(1);
    store::configure(workers);
    static HTTP1: std::sync::LazyLock<hyper::server::conn::http1::Builder> =
        std::sync::LazyLock::new(hyper::server::conn::http1::Builder::new);
    let addr: SocketAddr = "0.0.0.0:8080".parse().unwrap();
    let tls_addr: SocketAddr = "0.0.0.0:8081".parse().unwrap();
    let tls = tls_config();
    let threads: Vec<_> = (0..workers)
        .map(|_| {
            let service = service.clone();
            let listener = reuseport_listener(addr);
            let tls = tls.clone().map(|config| (tokio_rustls::TlsAcceptor::from(config), reuseport_listener(tls_addr)));
            std::thread::spawn(move || {
                let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
                runtime.block_on(async move {
                    if let Some((acceptor, listener)) = tls {
                        let service = service.clone();
                        tokio::spawn(async move {
                            let listener = tokio::net::TcpListener::from_std(listener).unwrap();
                            loop {
                                let Ok((socket, _)) = listener.accept().await else { continue };
                                let (acceptor, service) = (acceptor.clone(), service.clone());
                                tokio::spawn(async move {
                                    let Ok(stream) = acceptor.accept(socket).await else { return };
                                    let _ = HTTP1.serve_connection(TokioIo::new(stream), service).await;
                                });
                            }
                        });
                    }
                    let listener = tokio::net::TcpListener::from_std(listener).unwrap();
                    loop {
                        let Ok((socket, _)) = listener.accept().await else { continue };
                        let service = service.clone();
                        tokio::spawn(async move {
                            let _ = HTTP1.serve_connection(TokioIo::new(socket), service).await;
                        });
                    }
                })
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
