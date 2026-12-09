import 'dart:io';

import 'package:dox_core/dox_core.dart';

@Inject()
class WebSocketController {
  /// GET /ws: each message comes back on the same socket. A text message
  /// stays text, a binary message stays binary.
  void echo(WebSocket socket, DoxRequest req) {
    socket.listen(socket.add);
  }
}
