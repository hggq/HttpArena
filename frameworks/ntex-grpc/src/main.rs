use std::{convert::Infallible, io, path::Path};

use ntex::tls::server::{TlsServerAcceptor, TlsServerConfig};
use ntex::tls::{ALPN_H2, Rustls, x509::Identity};
use ntex::{http, server::LoadBalancing, service::ServiceFactory};
use ntex_grpc::server;

mod benchmark;
use benchmark::{SumReply, SumRequest};

#[global_allocator]
static GLOBAL: mimalloc::MiMalloc = mimalloc::MiMalloc;

#[derive(Clone)]
struct BenchmarkServer;

#[server(crate::benchmark::BenchmarkService)]
impl BenchmarkServer {
    #[method(GetSum)]
    async fn get_sum(&self, req: SumRequest) -> SumReply {
        SumReply {
            result: req.a.wrapping_add(req.b),
        }
    }
}

impl ServiceFactory<(), server::ServerRequest> for BenchmarkServer {
    type Res = server::ServerResponse;
    type Error = server::ServerError;
    type Service = BenchmarkServer;
    type InitError = Infallible;

    async fn create(&self, (): &()) -> Result<Self::Service, Self::InitError> {
        Ok(BenchmarkServer)
    }
}

fn tls_acceptor(cert: &Path, key: &Path) -> io::Result<TlsServerAcceptor<Rustls>> {
    let identity = Identity::from_pem(&std::fs::read(cert)?, &std::fs::read(key)?)
        .map_err(io::Error::other)?;
    let cfg = TlsServerConfig::new(identity)
        // gRPC requires HTTP/2, so `h2` is the only protocol offered.
        .alpn([ALPN_H2]);
    TlsServerAcceptor::new(&cfg, Rustls)
}

#[ntex::main]
async fn main() -> io::Result<()> {
    // ntex starts one worker per available CPU; each serves h2c with prior
    // knowledge, so the first bytes on a connection are the h2 preface.
    // Each worker accepts connections on its own `SO_REUSEPORT` listener.
    let mut srv = ntex::server::build()
        .backlog(8192)
        .load_balancing(LoadBalancing::Reuseport)
        .bind(
            "grpc",
            "0.0.0.0:8080",
            ntex::SharedCfg::default(),
            async |_| server::GrpcServer::new(BenchmarkServer),
        )?;

    // The harness mounts /certs only for the TLS profile, so a missing pair
    // leaves the TLS listener down instead of aborting startup.
    let cert = std::env::var("TLS_CERT").unwrap_or_else(|_| "/certs/server.crt".into());
    let key = std::env::var("TLS_KEY").unwrap_or_else(|_| "/certs/server.key".into());
    let (cert, key) = (Path::new(&cert), Path::new(&key));
    if cert.exists() && key.exists() {
        let tls = tls_acceptor(cert, key)?;
        srv = srv.bind(
            "grpc-tls",
            "0.0.0.0:8443",
            ntex::SharedCfg::default(),
            async move |_| http::over_tls(tls.clone(), server::GrpcServer::new(BenchmarkServer)),
        )?;
    }

    srv.run().await
}
