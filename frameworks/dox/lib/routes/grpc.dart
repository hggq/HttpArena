import 'package:dox_core/dox_core.dart';
import 'package:dox_grpc/dox_grpc.dart';
import 'package:httparena_dox/app/grpc/benchmark.service.dart';

/// The gRPC services. No prefix: gRPC clients call
/// `/<package.Service>/<method>` exactly.
class GrpcRouter extends Router {
  @override
  void register() {
    Grpc.register(BenchmarkService());
  }
}
