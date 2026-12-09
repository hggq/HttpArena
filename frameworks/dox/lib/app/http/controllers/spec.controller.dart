import 'package:dox_core/dox_core.dart';

/// /spec, for the h1 and h2 compliance suites. HEAD comes with GET.
@Inject()
class SpecController {
  /// GET /spec: a fixed text body (h2spec needs 5 bytes or more).
  String index(DoxRequest req) {
    return 'spec ok';
  }

  /// OPTIONS /spec: the body, if any, is read and dropped.
  Future<DoxResponse> options(DoxRequest req) async {
    await req.httpRequest.drain<void>();
    return response('').header('Allow', 'GET, HEAD, POST, OPTIONS');
  }

  /// GET and POST /spec/headers: each request header as `Name: Value`.
  Future<String> headers(DoxRequest req) async {
    await req.httpRequest.drain<void>();
    StringBuffer out = StringBuffer();
    req.headers.forEach((String name, dynamic value) {
      out.writeln('$name: $value');
    });
    return out.toString();
  }
}
