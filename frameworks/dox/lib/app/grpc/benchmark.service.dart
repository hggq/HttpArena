import 'package:dox_grpc/dox_grpc.dart';
import 'package:httparena_dox/generated/benchmark.pbgrpc.dart';

/// benchmark.BenchmarkService, made from protos/benchmark.proto.
class BenchmarkService extends BenchmarkServiceBase {
  /// GetSum: the sum of a and b.
  @override
  SumReply getSum(ServiceCall call, SumRequest request) {
    return SumReply(result: request.a + request.b);
  }
}
