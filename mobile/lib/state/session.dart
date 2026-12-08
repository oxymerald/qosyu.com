import 'package:flutter/widgets.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import '../api/api_client.dart';
import '../api/qosyu_api.dart';
import '../l10n/strings.dart';
import '../models/models.dart';

/// Where the token and the chosen language are kept between launches.
abstract class KeyValueStore {
  Future<String?> read(String key);
  Future<void> write(String key, String value);
  Future<void> delete(String key);
}

/// Encrypted storage of the phone (Android Keystore).
class SecureStore implements KeyValueStore {
  static const _storage = FlutterSecureStorage(aOptions: AndroidOptions(encryptedSharedPreferences: true));

  @override
  Future<String?> read(String key) => _storage.read(key: key);
  @override
  Future<void> write(String key, String value) => _storage.write(key: key, value: value);
  @override
  Future<void> delete(String key) => _storage.delete(key: key);
}

/// For tests.
class MemoryStore implements KeyValueStore {
  final values = <String, String>{};

  @override
  Future<String?> read(String key) async => values[key];
  @override
  Future<void> write(String key, String value) async => values[key] = value;
  @override
  Future<void> delete(String key) async => values.remove(key);
}

/// Who is logged in, and the app language. Screens listen to it through Provider.
class SessionStore extends ChangeNotifier {
  SessionStore({required this.api, required this.store}) {
    api.client.onUnauthorized = () => _signOut(expired: true);
  }

  final QosyuApi api;
  final KeyValueStore store;

  User? user;
  bool restoring = true;

  /// Set when the saved session could not be checked (no network): the app offers "retry".
  Object? restoreError;

  /// True after the server rejected the token, so the login screen can explain why.
  bool sessionExpired = false;
  Locale locale = const Locale('ru');

  /// Called after logout, so screens opened on top of the home screen are closed.
  VoidCallback? onSignedOut;

  bool get loggedIn => user != null;

  Future<void> restore() async {
    restoring = true;
    restoreError = null;
    notifyListeners();
    try {
      final lang = await store.read('lang');
      if (lang != null && S.languages.contains(lang)) locale = Locale(lang);
      final token = await store.read('token');
      if (token != null) {
        api.client.token = token;
        user = await api.me();
      }
    } on ApiException catch (error) {
      if (error.unauthorized) {
        await _forget();
      } else {
        restoreError = error;
      }
    } catch (error) {
      restoreError = error;
    }
    restoring = false;
    notifyListeners();
  }

  Future<void> login(String email, String password) async {
    final result = await api.login(email, password);
    api.client.token = result.token;
    await store.write('token', result.token);
    user = result.user;
    sessionExpired = false;
    notifyListeners();
  }

  Future<void> register({
    required String email,
    required String password,
    required String companyName,
    required String role,
  }) async {
    await api.register(email: email, password: password, companyName: companyName, role: role);
    await login(email, password);
  }

  /// Re-reads the account, e.g. to see whether an administrator approved it.
  Future<void> refreshUser() async {
    user = await api.me();
    notifyListeners();
  }

  Future<void> logout() => _signOut(expired: false);

  Future<void> setLanguage(String lang) async {
    locale = Locale(lang);
    notifyListeners();
    await store.write('lang', lang);
  }

  Future<void> _signOut({required bool expired}) async {
    if (user == null && api.client.token == null) return;
    await _forget();
    sessionExpired = expired;
    notifyListeners();
    onSignedOut?.call();
  }

  Future<void> _forget() async {
    api.client.token = null;
    user = null;
    await store.delete('token');
  }
}
