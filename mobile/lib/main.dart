import 'package:flutter/material.dart';

import 'api/api_client.dart';
import 'api/qosyu_api.dart';
import 'app.dart';
import 'state/session.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  final session = SessionStore(api: QosyuApi(ApiClient()), store: SecureStore());
  session.restore();
  runApp(QosyuApp(session: session));
}
