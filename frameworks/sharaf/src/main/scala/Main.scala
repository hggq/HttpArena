import java.net.InetSocketAddress
import java.nio.file.{Files, Paths}
import java.util.concurrent.Executors
import scala.util.control.NonFatal

import ba.sake.potateh.ServerConfig
import ba.sake.sharaf.{*, given}
import ba.sake.sharaf.potateh.{PotatehSharafServer, PotatehTls}

object Main {
  private val virtualThreads = Executors.newVirtualThreadPerTaskExecutor()
  private val database = Database.fromEnvironment()

  def main(args: Array[String]): Unit = {
    val routes = ArenaRoutes(JsonService.fromEnvironment(), database).routes
    val config = ServerConfig.Default
      .withBindAddress(new InetSocketAddress("0.0.0.0", 8080))
      .withMaxConnections(1_010_000)
      .withBacklog(8192)
      .withExecutor(virtualThreads)
    val routesHandler = SharafHandler.routes(routes)
    val gzipHandler = SharafHandler.gzip(routesHandler, GzipSettings.default.withLevel(3))
    val filesHandler = SharafHandler.files(Paths.get("/data"))
    val dispatcher: SharafHandler = context =>
      context.params.path.segments.headOption match {
        case Some("json")   => gzipHandler.handle(context)
        case Some("static") => filesHandler.handle(context)
        case _              => routesHandler.handle(context)
      }
    val handler = SharafHandler.exceptions(dispatcher, ExceptionMapper.default)
    val cert = Paths.get(sys.env.getOrElse("TLS_CERT", "/certs/server.crt"))
    val key = Paths.get(sys.env.getOrElse("TLS_KEY", "/certs/server.key"))
    val benchmarkServers = if Files.isRegularFile(cert) && Files.isRegularFile(key) then {
      val tlsConfig = PotatehTls.configure(
        config.withBindAddress(new InetSocketAddress("0.0.0.0", 8081)),
        new TlsConfig(ArenaTls.context(cert, key))
      )
      Seq(
        PotatehSharafServer(handler, "0.0.0.0", 8080).withConfig(config),
        PotatehSharafServer(handler, "0.0.0.0", 8081).withConfig(tlsConfig)
      )
    } else Seq(PotatehSharafServer(handler, "0.0.0.0", 8080).withConfig(config))
    val rotationCert = Paths.get("/certs-tls/server.crt")
    val rotationKey = Paths.get("/certs-tls/server.key")
    val rotationServers = Option.when(Files.isRegularFile(rotationCert) && Files.isRegularFile(rotationKey)) {
      val rotationConfig = config
        .withBindAddress(new InetSocketAddress("0.0.0.0", 9000))
        .withServerSocketFactory(() => ArenaTls.reloadingSocket(rotationCert, rotationKey))
      PotatehSharafServer(handler, "0.0.0.0", 9000).withConfig(rotationConfig)
    }
    val servers = benchmarkServers ++ rotationServers
    Runtime.getRuntime.addShutdownHook(
      new Thread(
        () => {
          servers.foreach(_.stop())
          database.foreach(_.close())
          virtualThreads.shutdownNow()
          ()
        },
        "sharaf-potateh-shutdown"
      )
    )
    try servers.foreach(_.start())
    catch {
      case NonFatal(error) =>
        servers.reverseIterator.foreach { server =>
          try server.stop()
          catch { case NonFatal(stopError) => error.addSuppressed(stopError) }
        }
        throw error
    }
  }
}
