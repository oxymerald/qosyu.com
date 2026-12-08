import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:qosyu/api/api_client.dart';
import 'package:qosyu/api/qosyu_api.dart';
import 'package:qosyu/app.dart';
import 'package:qosyu/state/session.dart';

SessionStore _session(MockClient server, [MemoryStore? store]) => SessionStore(
      api: QosyuApi(ApiClient(baseUrl: 'https://example.test', client: server)),
      store: store ?? MemoryStore(),
    );

void main() {
  testWidgets('without a saved session the login screen validates input', (tester) async {
    final session = _session(MockClient((_) async => http.Response('{}', 500)));
    await session.restore();
    await tester.pumpWidget(QosyuApp(session: session));
    await tester.pumpAndSettle();

    expect(find.text('Войти'), findsOneWidget);
    await tester.tap(find.text('Войти'));
    await tester.pump();
    expect(find.text('Введите email'), findsOneWidget);
    expect(find.text('Заполните поле'), findsOneWidget);
  });

  testWidgets('a saved token opens the business tabs; Kazakh is remembered', (tester) async {
    final store = MemoryStore()
      ..values['token'] = 'saved'
      ..values['lang'] = 'kk';
    final session = _session(
      MockClient((request) async {
        if (request.url.path == '/auth/me') {
          return http.Response('{"id": 1, "email": "cafe@x.kz", "role": "sme", "company_name": "Cafe"}', 200,
              headers: {'content-type': 'application/json'});
        }
        return http.Response('[]', 200, headers: {'content-type': 'application/json'});
      }),
      store,
    );
    await session.restore();
    await tester.pumpWidget(QosyuApp(session: session));
    await tester.pumpAndSettle();

    expect(find.text('Өтінімдер'), findsOneWidget); // bottom tab
    expect(find.text('Жаңа өтінім'), findsOneWidget); // button on the empty list
    expect(find.byType(NavigationBar), findsOneWidget);
  });

  testWidgets('an unreachable server offers retry instead of logging out', (tester) async {
    final store = MemoryStore()..values['token'] = 'saved';
    final session = _session(MockClient((_) async => throw http.ClientException('offline')), store);
    await session.restore();
    await tester.pumpWidget(QosyuApp(session: session));
    await tester.pumpAndSettle();

    expect(find.text('Повторить'), findsOneWidget);
    expect(store.values['token'], 'saved');
  });
}
