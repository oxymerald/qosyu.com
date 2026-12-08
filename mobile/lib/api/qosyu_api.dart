import '../models/models.dart';
import 'api_client.dart';

/// Every server call the app makes, one method per endpoint (see app/routers/*.py).
class QosyuApi {
  QosyuApi(this.client);

  final ApiClient client;

  List<Map<String, dynamic>> _list(dynamic data) =>
      [for (final item in (data as List? ?? const [])) item as Map<String, dynamic>];

  // ---- Account ----

  Future<AuthResult> login(String email, String password) async {
    final data = await client.post('/auth/login', {'email': email.trim(), 'password': password});
    return AuthResult(data['access_token'] as String, User.fromJson(data['user'] as Map<String, dynamic>));
  }

  Future<User> register({
    required String email,
    required String password,
    required String companyName,
    required String role,
  }) async {
    final data = await client.post('/auth/register', {
      'email': email.trim(),
      'password': password,
      'company_name': companyName.trim(),
      'role': role,
      'consent': true,
    });
    return User.fromJson(data as Map<String, dynamic>);
  }

  Future<User> me() async => User.fromJson(await client.get('/auth/me') as Map<String, dynamic>);

  /// {"telegram_enabled": bool, "telegram_bot": "name" | null}
  Future<Map<String, dynamic>> features() async => await client.get('/auth/features') as Map<String, dynamic>;

  /// One-time code; the bot links the account when opened with t.me/<bot>?start=<code>.
  Future<String> telegramLinkCode() async => (await client.post('/auth/telegram-link-code'))['code'] as String;

  // ---- Business ----

  Future<List<WasteRequest>> myRequests({int limit = 50, int offset = 0}) async {
    final data = await client.get('/requests/my', query: {'limit': '$limit', 'offset': '$offset'});
    return _list(data).map(WasteRequest.fromJson).toList();
  }

  Future<WasteRequest> createRequest({
    required String wasteType,
    required double weightKg,
    required double latitude,
    required double longitude,
    String? address,
    String? pickupNote,
    String? pickupFrom,
    String? pickupTo,
  }) async {
    final data = await client.post('/requests/create', {
      'waste_type': wasteType,
      'weight_kg': weightKg,
      'latitude': latitude,
      'longitude': longitude,
      if (address != null && address.trim().isNotEmpty) 'address': address.trim(),
      if (pickupNote != null && pickupNote.trim().isNotEmpty) 'pickup_note': pickupNote.trim(),
      if (pickupFrom != null) 'pickup_from': pickupFrom,
      if (pickupTo != null) 'pickup_to': pickupTo,
    });
    return WasteRequest.fromJson(data as Map<String, dynamic>);
  }

  Future<void> cancelRequest(int id) => client.delete('/requests/$id');

  Future<void> confirmPickup(int id) => client.post('/requests/$id/confirm');

  Future<EsgReport> esg() async => EsgReport.fromJson(await client.get('/analytics/esg/sme') as Map<String, dynamic>);

  // ---- Recycler ----

  Future<List<Zone>> openZones() async => _list(await client.get('/clustering/zones/open')).map(Zone.fromJson).toList();

  Future<List<Zone>> myZones() async => _list(await client.get('/recycler/zones/my')).map(Zone.fromJson).toList();

  Future<List<CompletedZone>> completedZones() async =>
      _list(await client.get('/recycler/zones/completed')).map(CompletedZone.fromJson).toList();

  /// Groups pending requests into zones (model P or DBSCAN on the server). Returns its message.
  Future<String> generateZones() async => (await client.post('/clustering/generate-zones', {}))['message'] as String;

  Future<RoutePlan> zoneRoute(int zoneId) async =>
      RoutePlan.fromJson(await client.get('/recycler/zones/$zoneId/route') as Map<String, dynamic>);

  Future<void> assignZone(int zoneId) => client.post('/recycler/zones/$zoneId/assign');

  Future<void> releaseZone(int zoneId) => client.post('/recycler/zones/$zoneId/release');

  /// [weights]: request id → weighed kg; points left out keep their declared weight.
  Future<void> completeZone(int zoneId, Map<int, double> weights) => client.post(
        '/recycler/zones/$zoneId/complete',
        {'weights': {for (final entry in weights.entries) '${entry.key}': entry.value}},
      );

  // ---- Administrator ----

  Future<List<AdminUser>> adminUsers({String search = ''}) async {
    final data = await client.get('/admin/users', query: {
      'limit': '100',
      if (search.trim().isNotEmpty) 'search': search.trim(),
    });
    return _list(data).map(AdminUser.fromJson).toList();
  }

  Future<void> moderateUser(int id, {bool? isActive, bool? isApproved}) => client.patch('/admin/users/$id', {
        if (isActive != null) 'is_active': isActive,
        if (isApproved != null) 'is_approved': isApproved,
      });

  /// See app/services/pilot_metrics.py for the shape.
  Future<Map<String, dynamic>> pilotMetrics({int days = 30}) async =>
      await client.get('/admin/pilot-metrics', query: {'days': '$days'}) as Map<String, dynamic>;
}
