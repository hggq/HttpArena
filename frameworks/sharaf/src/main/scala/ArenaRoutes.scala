import java.io.OutputStream
import java.util.concurrent.locks.LockSupport

import ba.sake.querson.QueryStringRW
import ba.sake.sharaf.{*, given}
import sttp.model.StatusCode

case class SumQuery(a: Long = 0L, b: Long = 0L) derives QueryStringRW

case class JsonQuery(m: Long = 1L) derives QueryStringRW

case class DatabaseQuery(min: Int = 10, max: Int = 50, limit: Int = 50) derives QueryStringRW

final class ArenaRoutes(json: JsonService, database: Option[Database]) {

  val routes: Routes = Routes {
    case GET -> Path("pipeline") => Response.withBody("ok")
    case GET -> Path("baseline11") => Response.withBody(querySum.toString)
    case POST -> Path("baseline11") =>
      val body = Request.current.bodyString.trim.toLongOption.getOrElse(0L)
      Response.withBody((querySum + body).toString)
    case POST -> Path("echo") => binaryEcho()
    case POST -> Path("spec") => binaryEcho()
    case GET -> Path("spec") => specText
    case HEAD -> Path("spec") => specText
    case OPTIONS -> Path("spec") =>
      discardRequestBody()
      Response.withBody("").settingHeader("Allow", "GET, HEAD, POST, OPTIONS")
    case GET -> Path("spec", "headers") => specHeaders()
    case POST -> Path("spec", "headers") => specHeaders()
    case GET -> Path("json", param[Int](count)) =>
      val multiplier = Request.current.queryParams[JsonQuery].m
      Response.withBody(json.payload(count, multiplier))
    case GET -> Path("delay", param[Long](milliseconds)) =>
      val delay = milliseconds.max(0L)
      parkFor(delay)
      Response.withBody(delay.toString)
    case GET -> Path("async-db") =>
      withDatabase { db =>
        val query = Request.current.queryParams[DatabaseQuery]
        Response.withBody(db.items(query.min, query.max, query.limit))
      }
    case GET -> Path("fortunes") =>
      withDatabase(db => Response.withBody(renderFortunes(db.fortunes())))
  }

  /** Waits like Thread.sleep without its side effect on a virtual thread: Thread.sleep leaves the park permit set,
    * so the connection's next socket read wakes at once and the JDK deregisters and re-registers the socket with epoll
    * (three extra epoll_ctl calls and a read per request). parkNanos leaves the permit as it found it.
    */
  private def parkFor(millis: Long): Unit = {
    val deadline = System.nanoTime() + millis * 1_000_000L
    var remaining = deadline - System.nanoTime()
    while remaining > 0 do {
      LockSupport.parkNanos(remaining)
      if Thread.interrupted() then throw new InterruptedException()
      remaining = deadline - System.nanoTime()
    }
  }

  // Sharaf hands a byte array body to Potateh without copying it and derives Content-Length from it.
  private def binaryEcho()(using r: Request): Response[Array[Byte]] =
    Response.withBody(r.bodyInputStream.readAllBytes())

  private val specText = Response.withBody("spec ok")

  private def discardRequestBody()(using r: Request): Unit = {
    r.bodyInputStream.transferTo(OutputStream.nullOutputStream())
    ()
  }

  private def specHeaders()(using r: Request): Response[String] = {
    discardRequestBody()
    val headers = r.headers.iterator.flatMap { (name, values) =>
      values.iterator.map(value => s"${name.value}: $value")
    }
    Response.withBody(headers.mkString("\n"))
  }

  private def querySum(using r: Request): Long = {
    val query = r.queryParams[SumQuery]
    query.a + query.b
  }

  private def withDatabase(handle: Database => Response[?]): Response[?] =
    database match {
      case Some(db) => handle(db)
      case None =>
        Response
          .withStatus(StatusCode.InternalServerError)
          .withBody("database unavailable")
    }

  private def renderFortunes(rows: Seq[Fortune]) = {
    val allRows = rows
      .appended(Fortune(0, "Additional fortune added at request time."))
      .sortBy(_.message)
    val renderedRows = allRows.map { fortune =>
      html"<tr><td>${fortune.id}</td><td>${fortune.message}</td></tr>"
    }
    html"""
      <!DOCTYPE html>
      <html>
      <head><title>Fortunes</title></head>
      <body><table>${renderedRows}</table></body>
      </html>
    """
  }
}
