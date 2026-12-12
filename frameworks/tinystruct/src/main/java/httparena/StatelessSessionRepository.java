package httparena;

import org.tinystruct.http.MemorySession;
import org.tinystruct.http.Session;
import org.tinystruct.http.SessionManager;
import org.tinystruct.http.SessionRepository;

/**
 * Session storage for a stateless API: sessions live only for the request that created them.
 * <p>
 * The benchmark endpoints never use a session, and the load generators never send the
 * {@code JSESSIONID} cookie back, so the default in-memory repository would keep one session per
 * request for its 30-minute lifetime. Selected with {@code default.session.repository} in
 * {@code application.properties}, the framework's documented way to choose a session backend.
 */
public class StatelessSessionRepository implements SessionRepository {

    public StatelessSessionRepository(SessionManager manager) {
        // SessionManager instantiates repositories with this constructor; nothing to keep.
    }

    @Override
    public Session findById(String sessionId) {
        return null; // nothing is stored, so no id is ever found again
    }

    @Override
    public Session create(String sessionId) {
        return new MemorySession(sessionId); // usable for this request, then garbage
    }

    @Override
    public void delete(String sessionId) {
        // nothing stored
    }
}
