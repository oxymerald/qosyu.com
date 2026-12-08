import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:qosyu/api/api_client.dart';
import 'package:qosyu/api/qosyu_api.dart';

void main() {
  test('sends the token and JSON, decodes UTF-8 answers', () async {
    late http.Request seen;
    final client = ApiClient(
      baseUrl: 'https://example.test',
      client: MockClient((request) async {
        seen = request;
        return http.Response.bytes(utf8.encode('{"message": "Создано зон: 2"}'), 200,
            headers: {'content-type': 'application/json'});
      }),
    )..token = 'abc';
    final message = await QosyuApi(client).generateZones();
    expect(message, 'Создано зон: 2');
    expect(seen.method, 'POST');
    expect(seen.url.toString(), 'https://example.test/clustering/generate-zones');
    expect(seen.headers['Authorization'], 'Bearer abc');
    expect(jsonDecode(seen.body), <String, dynamic>{});
  });

  test('server errors carry the detail text; validation lists are joined', () async {
    final client = ApiClient(
      baseUrl: 'https://example.test',
      client: MockClient((request) async => request.url.path == '/requests/create'
          ? http.Response.bytes(utf8.encode(jsonEncode({
              'detail': [
                {'loc': ['body'], 'msg': 'Value error, Окно приёма должно быть не короче часа'},
              ],
            })), 422)
          : http.Response.bytes(utf8.encode('{"detail": "Заявка уже взята"}'), 409)),
    );
    final api = QosyuApi(client);
    await expectLater(
      api.cancelRequest(1),
      throwsA(isA<ApiException>().having((e) => e.message, 'message', 'Заявка уже взята').having((e) => e.status, 'status', 409)),
    );
    await expectLater(
      api.createRequest(wasteType: 'cardboard', weightKg: 1, latitude: 47, longitude: 51, pickupFrom: '09:00', pickupTo: '09:30'),
      throwsA(isA<ApiException>().having((e) => e.message, 'message', 'Окно приёма должно быть не короче часа')),
    );
  });

  test('401 with the current token ends the session; network errors are typed', () async {
    var expired = 0;
    final client = ApiClient(
      baseUrl: 'https://example.test',
      client: MockClient((request) async {
        if (request.url.path == '/auth/me') return http.Response('{"detail": "Unauthorized"}', 401);
        throw http.ClientException('connection refused');
      }),
    )
      ..token = 't'
      ..onUnauthorized = () => expired++;
    final api = QosyuApi(client);
    await expectLater(api.me(), throwsA(isA<ApiException>().having((e) => e.unauthorized, 'unauthorized', true)));
    expect(expired, 1);
    await expectLater(api.openZones(), throwsA(isA<ApiException>().having((e) => e.kind, 'kind', ApiErrorKind.offline)));
  });
}
