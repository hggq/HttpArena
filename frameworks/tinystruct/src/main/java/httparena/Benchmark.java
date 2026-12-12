package httparena;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import org.tinystruct.AbstractApplication;
import org.tinystruct.ApplicationException;
import org.tinystruct.data.component.Builder;
import org.tinystruct.data.component.Builders;
import org.tinystruct.http.Header;
import org.tinystruct.http.Request;
import org.tinystruct.http.Response;
import org.tinystruct.system.annotation.Action;

/**
 * HttpArena endpoints, served by tinystruct's Netty module (tinystruct-netty-http-server).
 * <p>
 * Every route is a plain {@code @Action}; the framework injects the {@link Request} and
 * {@link Response}. The actions have no {@code mode}, so the same code also runs from the CLI:
 * {@code bin/dispatcher pipeline}, {@code bin/dispatcher baseline11}, {@code bin/dispatcher json/5}.
 * <p>
 * Endpoints:
 * <ul>
 *   <li>{@code /baseline11} - sum of integer query parameters and body (GET/POST, Content-Length or chunked)</li>
 *   <li>{@code /pipeline} - fixed {@code ok} response for HTTP/1.1 pipelining</li>
 *   <li>{@code /json/{count}?m=N} - first {@code count} items from {@code dataset.json} with computed totals</li>
 *   <li>{@code /delay/{ms}} - waits {@code ms} milliseconds asynchronously ({@code isAsync = true}) and echoes {@code ms}</li>
 * </ul>
 * <p>
 * {@code /delay/{ms}} is marked {@code isAsync = true}, so the Netty server offloads it from the
 * event loop onto its async executor (virtual threads when {@code server.virtual_threads=true}).
 */
public class Benchmark extends AbstractApplication {

    private static final String TEXT_PLAIN = "text/plain; charset=UTF-8";
    private static final String APPLICATION_JSON = "application/json; charset=UTF-8";
    private static final String DEFAULT_DATASET_PATH = "/data/dataset.json";

    private record Item(
            int id,
            String name,
            String category,
            int price,
            int quantity,
            boolean active,
            String[] tags,
            int ratingScore,
            int ratingCount) {}

    private volatile List<Item> dataset = Collections.emptyList();

    @Override
    public void init() {
        this.setTemplateRequired(false);
        this.dataset = loadDataset();
    }

    @Override
    public String version() {
        return "1.0.0";
    }

    /**
     * Sum of every query parameter that parses as an integer, plus the request body when it is
     * one. Handles GET and POST, with a Content-Length or a chunked body.
     */
    @Action(value = "baseline11", description = "Sum of the integer query parameters and the body")
    public String baseline(Request<?, ?> request, Response<?, ?> response) {
        long total = 0;
        if (request != null) {
            String[] names = request.parameterNames();
            if (names != null) {
                for (String name : names) {
                    total += parseOrDefault(request.getParameter(name), 0L);
                }
            }
            total += parseOrDefault(request.body(), 0L);
        }

        if (response != null) { // null when run from the CLI
            response.addHeader(Header.CONTENT_TYPE.name(), TEXT_PLAIN);
        }
        return Long.toString(total);
    }

    @Action(value = "pipeline", description = "Fixed response for the pipelining profile")
    public String pipeline(Response<?, ?> response) {
        if (response != null) { // null when run from the CLI
            response.addHeader(Header.CONTENT_TYPE.name(), TEXT_PLAIN);
        }
        return "ok";
    }

    /**
     * Return the first {@code count} items from {@code dataset.json} with
     * {@code total = price * quantity * m} serialized per request via {@link Builder}/{@link Builders}.
     */
    @Action(value = "json", description = "Return the first count items from dataset.json with computed totals")
    public String json(int count, Request<?, ?> request, Response<?, ?> response) {
        long m = parseOrDefault(request != null ? request.getParameter("m") : null, 1L);
        List<Item> items = this.dataset;
        int n = Math.max(0, Math.min(count, items.size()));

        Builders outItems = new Builders();
        for (int i = 0; i < n; i++) {
            Item item = items.get(i);
            Builder rating = new Builder();
            rating.put("score", item.ratingScore());
            rating.put("count", item.ratingCount());

            Builder entry = new Builder();
            entry.put("id", item.id());
            entry.put("name", item.name());
            entry.put("category", item.category());
            entry.put("price", item.price());
            entry.put("quantity", item.quantity());
            entry.put("active", item.active());
            entry.put("tags", item.tags());
            entry.put("rating", rating);
            entry.put("total", (long) item.price() * item.quantity() * m);
            outItems.add(entry);
        }

        Builder out = new Builder();
        out.put("items", outItems);
        out.put("count", n);

        if (response != null) { // null when run from the CLI
            response.addHeader(Header.CONTENT_TYPE.name(), APPLICATION_JSON);
        }
        return out.toString();
    }

    /**
     * Wait for {@code ms} milliseconds asynchronously and return {@code ms} as plain text.
     */
    @Action(value = "delay", description = "Wait for ms milliseconds and echo ms", isAsync = true)
    public String delay(int ms, Response<?, ?> response) throws ApplicationException {
        if (ms > 0) {
            try {
                Thread.sleep(ms);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                throw new ApplicationException("Delay interrupted", e);
            }
        }
        if (response != null) { // null when run from the CLI
            response.addHeader(Header.CONTENT_TYPE.name(), TEXT_PLAIN);
        }
        return Integer.toString(ms);
    }

    private static List<Item> loadDataset() {
        String configured = System.getProperty("dataset.path");
        if (configured == null || configured.isEmpty()) {
            configured = System.getenv("DATASET_PATH");
        }
        Path path = Path.of((configured != null && !configured.isEmpty()) ? configured : DEFAULT_DATASET_PATH);
        if (!Files.isRegularFile(path)) {
            return Collections.emptyList();
        }
        try {
            String content = Files.readString(path, StandardCharsets.UTF_8);
            Builders raw = new Builders();
            raw.parse(content);
            List<Item> loaded = new ArrayList<>(raw.size());
            for (Builder b : raw) {
                String[] tags = extractTags(b.get("tags"));
                Builder rating = (Builder) b.get("rating");
                int ratingScore = rating != null ? toInt(rating.get("score")) : 0;
                int ratingCount = rating != null ? toInt(rating.get("count")) : 0;
                loaded.add(new Item(
                        toInt(b.get("id")),
                        String.valueOf(b.get("name")),
                        String.valueOf(b.get("category")),
                        toInt(b.get("price")),
                        toInt(b.get("quantity")),
                        Boolean.TRUE.equals(b.get("active")),
                        tags,
                        ratingScore,
                        ratingCount));
            }
            return Collections.unmodifiableList(loaded);
        } catch (IOException | ApplicationException e) {
            throw new IllegalStateException("Failed to load dataset from " + path, e);
        }
    }

    private static String[] extractTags(Object rawTags) {
        if (!(rawTags instanceof Builders tagBuilders)) {
            return new String[0];
        }
        String[] tags = new String[tagBuilders.size()];
        for (int i = 0; i < tagBuilders.size(); i++) {
            Builder t = tagBuilders.get(i);
            tags[i] = t.isSingleValue() ? String.valueOf(t.getValue()) : String.valueOf(t);
        }
        return tags;
    }

    private static int toInt(Object value) {
        if (value instanceof Number n) {
            return n.intValue();
        }
        if (value == null) {
            return 0;
        }
        return Integer.parseInt(String.valueOf(value).trim());
    }

    private static long parseOrDefault(String value, long defaultValue) {
        if (value == null || value.isEmpty()) {
            return defaultValue;
        }
        try {
            return Long.parseLong(value.trim());
        } catch (NumberFormatException e) {
            return defaultValue;
        }
    }
}
