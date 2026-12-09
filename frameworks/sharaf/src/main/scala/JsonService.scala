import java.nio.file.{Files, Path}

import ba.sake.tupson.*

case class Rating(score: Int, count: Int) derives JsonRW

case class Item(
    id: Int,
    name: String,
    category: String,
    price: Long,
    quantity: Long,
    active: Boolean,
    tags: Seq[String],
    rating: Rating,
    total: Long = 0
) derives JsonRW

case class Payload(items: Seq[Item], count: Int) derives JsonRW

final class JsonService(dataset: Seq[Item]) {
  def payload(count: Int, multiplier: Long): Payload = {
    val items = dataset.take(count.max(0)).map { item =>
      item.copy(total = item.price * item.quantity * multiplier)
    }
    Payload(items, items.size)
  }
}

object JsonService {
  def fromEnvironment(): JsonService = {
    val datasetPath = Path.of(sys.env.getOrElse("DATASET_PATH", "/data/dataset.json"))
    new JsonService(Files.readString(datasetPath).parseJson[Seq[Item]])
  }
}
