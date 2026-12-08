import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

import '../config.dart';

/// What went wrong with a request. [kind] lets screens show a translated text
/// for network problems; server errors carry the server's own message.
enum ApiErrorKind { offline, timeout, server }

class ApiException implements Exception {
  ApiException(this.message, {this.status, this.kind = ApiErrorKind.server});

  final String message;
  final int? status;
  final ApiErrorKind kind;

  bool get unauthorized => status == 401;

  @override
  String toString() => message;
}

/// JSON over HTTP with the bearer token. Screens use [QosyuApi], not this class.
class ApiClient {
  ApiClient({http.Client? client, this.baseUrl = apiBase}) : _http = client ?? http.Client();

  final http.Client _http;
  final String baseUrl;

  /// Access token of the logged-in user, sent with every request.
  String? token;

  /// Called when the server rejects the token (expired, password changed, blocked).
  void Function()? onUnauthorized;

  /// Render Free sleeps; the first request after a pause can take up to a minute.
  static const timeout = Duration(seconds: 75);

  Future<dynamic> get(String path, {Map<String, String>? query}) => send('GET', path, query: query);
  Future<dynamic> post(String path, [Object? body]) => send('POST', path, body: body);
  Future<dynamic> patch(String path, [Object? body]) => send('PATCH', path, body: body);
  Future<dynamic> delete(String path) => send('DELETE', path);

  Future<dynamic> send(String method, String path, {Map<String, String>? query, Object? body}) async {
    var uri = Uri.parse('$baseUrl$path');
    if (query != null && query.isNotEmpty) uri = uri.replace(queryParameters: query);
    final request = http.Request(method, uri)..headers['Accept'] = 'application/json';
    final sentToken = token;
    if (sentToken != null) request.headers['Authorization'] = 'Bearer $sentToken';
    if (body != null) {
      request.headers['Content-Type'] = 'application/json';
      request.body = jsonEncode(body);
    }

    final http.Response response;
    try {
      response = await http.Response.fromStream(await _http.send(request).timeout(timeout));
    } on TimeoutException {
      throw ApiException('timeout', kind: ApiErrorKind.timeout);
    } on SocketException {
      throw ApiException('offline', kind: ApiErrorKind.offline);
    } on http.ClientException {
      throw ApiException('offline', kind: ApiErrorKind.offline);
    }

    final text = utf8.decode(response.bodyBytes);
    dynamic data;
    if (text.isNotEmpty) {
      try {
        data = jsonDecode(text);
      } on FormatException {
        data = text;
      }
    }
    if (response.statusCode >= 200 && response.statusCode < 300) return data;
    // Only a request that carried the current token can end the session.
    if (response.statusCode == 401 && sentToken != null && sentToken == token) onUnauthorized?.call();
    throw ApiException(errorDetail(data) ?? 'HTTP ${response.statusCode}', status: response.statusCode);
  }

  /// FastAPI errors: {"detail": "text"} or {"detail": [{"msg": "..."}]} for validation.
  static String? errorDetail(dynamic data) {
    if (data is! Map || data['detail'] == null) return null;
    final detail = data['detail'];
    if (detail is String) return detail;
    if (detail is List && detail.isNotEmpty) {
      return detail
          .map((e) => e is Map ? '${e['msg'] ?? ''}'.replaceFirst('Value error, ', '') : '$e')
          .join('\n');
    }
    return '$detail';
  }
}
