import 'package:dox_core/dox_core.dart';
import 'package:dox_http_server/dox_http_server.dart';
import 'package:httparena_dox/config/app.dart';

void main() async {
  Dox().initialize(appConfig);
  await Dox().startServer(server: DoxHttpServer.binder);
}
