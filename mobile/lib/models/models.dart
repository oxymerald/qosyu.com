// Data the server sends, as Dart classes. Field names follow the API (app/schemas.py).

double _num(Object? value, [double fallback = 0]) => (value as num?)?.toDouble() ?? fallback;
double? _numOrNull(Object? value) => (value as num?)?.toDouble();
DateTime? _date(Object? value) => value is String ? DateTime.tryParse(value)?.toLocal() : null;
String? _text(Object? value) => value is String && value.isNotEmpty ? value : null;

class User {
  User({
    required this.id,
    required this.email,
    required this.role,
    this.companyName,
    this.isApproved = false,
    this.telegramLinked = false,
  });

  factory User.fromJson(Map<String, dynamic> json) => User(
        id: json['id'] as int,
        email: json['email'] as String,
        role: json['role'] as String,
        companyName: _text(json['company_name']),
        isApproved: json['is_approved'] == true,
        telegramLinked: json['telegram_linked'] == true,
      );

  final int id;
  final String email;

  /// sme | recycler | admin
  final String role;
  final String? companyName;
  final bool isApproved;
  final bool telegramLinked;

  bool get isSme => role == 'sme';
  bool get isRecycler => role == 'recycler';
  bool get isAdmin => role == 'admin';

  /// A recycler sees requests and zones only after an administrator approves the account.
  bool get awaitingApproval => isRecycler && !isApproved;

  String get displayName => companyName ?? email;
}

class AuthResult {
  AuthResult(this.token, this.user);

  final String token;
  final User user;
}

/// Request statuses in the order a pickup goes through them.
const requestStatuses = ['pending', 'clustered', 'assigned', 'collected', 'verified'];

/// Waste types a business can hand over (the same four as on the site).
const wasteTypes = ['cardboard', 'plastic', 'glass', 'metal'];

class WasteRequest {
  WasteRequest({
    required this.id,
    required this.wasteType,
    required this.weightKg,
    required this.latitude,
    required this.longitude,
    required this.status,
    this.actualWeightKg,
    this.address,
    this.pickupNote,
    this.pickupFrom,
    this.pickupTo,
    this.createdAt,
    this.assignedAt,
    this.collectedAt,
    this.verifiedAt,
  });

  factory WasteRequest.fromJson(Map<String, dynamic> json) => WasteRequest(
        id: json['id'] as int,
        wasteType: json['waste_type'] as String,
        weightKg: _num(json['weight_kg']),
        actualWeightKg: _numOrNull(json['actual_weight_kg']),
        latitude: _num(json['latitude']),
        longitude: _num(json['longitude']),
        status: json['status'] as String,
        address: _text(json['address']),
        pickupNote: _text(json['pickup_note']),
        pickupFrom: _text(json['pickup_from']),
        pickupTo: _text(json['pickup_to']),
        createdAt: _date(json['created_at']),
        assignedAt: _date(json['assigned_at']),
        collectedAt: _date(json['collected_at']),
        verifiedAt: _date(json['verified_at']),
      );

  final int id;
  final String wasteType;
  final double weightKg;
  final double? actualWeightKg;
  final double latitude;
  final double longitude;
  final String status;
  final String? address;
  final String? pickupNote;
  final String? pickupFrom;
  final String? pickupTo;
  final DateTime? createdAt;
  final DateTime? assignedAt;
  final DateTime? collectedAt;
  final DateTime? verifiedAt;

  /// Weighed at pickup if the recycler entered it, declared otherwise.
  double get effectiveWeightKg => actualWeightKg ?? weightKg;

  /// The server allows cancelling until a recycler takes the zone.
  bool get canCancel => status == 'pending' || status == 'clustered';
  bool get canConfirm => status == 'collected';
}

class Zone {
  Zone({
    required this.id,
    required this.centroidLat,
    required this.centroidLon,
    required this.totalWeightKg,
    required this.requestCount,
    required this.status,
    this.radiusKm,
    this.routeSource,
  });

  factory Zone.fromJson(Map<String, dynamic> json) => Zone(
        id: json['id'] as int,
        centroidLat: _num(json['centroid_lat']),
        centroidLon: _num(json['centroid_lon']),
        totalWeightKg: _num(json['total_weight_kg']),
        requestCount: (json['request_count'] as num?)?.toInt() ?? 0,
        status: json['status'] as String,
        radiusKm: _numOrNull(json['radius_km']),
        routeSource: _text((json['optimized_route'] as Map?)?['source']),
      );

  final int id;
  final double centroidLat;
  final double centroidLon;
  final double totalWeightKg;
  final int requestCount;

  /// open | assigned | in_progress | completed
  final String status;
  final double? radiusKm;

  /// qosyu_p when model P planned the zone.
  final String? routeSource;

  bool get isOpen => status == 'open';
  bool get plannedByModel => routeSource == 'qosyu_p';
}

class RouteStop {
  RouteStop({
    required this.order,
    required this.requestId,
    required this.lat,
    required this.lon,
    required this.wasteType,
    required this.weightKg,
    this.company,
    this.address,
    this.pickupNote,
    this.pickupFrom,
    this.pickupTo,
    this.plannedAt,
  });

  factory RouteStop.fromJson(Map<String, dynamic> json) => RouteStop(
        order: (json['order'] as num).toInt(),
        requestId: json['request_id'] as int,
        lat: _num(json['lat']),
        lon: _num(json['lon']),
        wasteType: json['waste_type'] as String? ?? '',
        weightKg: _num(json['weight_kg']),
        company: _text(json['company']),
        address: _text(json['address']),
        pickupNote: _text(json['pickup_note']),
        pickupFrom: _text(json['pickup_from']),
        pickupTo: _text(json['pickup_to']),
        plannedAt: _text(json['planned_at']),
      );

  final int order;
  final int requestId;
  final double lat;
  final double lon;
  final String wasteType;
  final double weightKg;
  final String? company;
  final String? address;
  final String? pickupNote;
  final String? pickupFrom;
  final String? pickupTo;

  /// Planned arrival "HH:MM" from model P, when available.
  final String? plannedAt;

  /// 2GIS expects longitude first.
  Uri get twoGisUrl => Uri.parse('https://2gis.kz/routeSearch/rsType/car/to/$lon,$lat');
}

class RoutePlan {
  RoutePlan({
    required this.zoneId,
    required this.distanceKm,
    required this.durationMin,
    required this.totalWeightKg,
    required this.approximate,
    required this.stops,
    required this.geometry,
    this.source,
    this.startLat,
    this.startLon,
  });

  factory RoutePlan.fromJson(Map<String, dynamic> json) {
    final start = json['start'] as Map?;
    return RoutePlan(
      zoneId: json['zone_id'] as int,
      distanceKm: _num(json['distance_km']),
      durationMin: (json['duration_min'] as num?)?.toInt() ?? 0,
      totalWeightKg: _num(json['total_weight_kg']),
      approximate: json['approximate'] == true,
      source: _text(json['source']),
      startLat: _numOrNull(start?['lat']),
      startLon: _numOrNull(start?['lon']),
      stops: [
        for (final stop in (json['stops'] as List? ?? const []))
          RouteStop.fromJson(stop as Map<String, dynamic>),
      ],
      // [[lat, lon], ...]; anything malformed is skipped rather than breaking the screen.
      geometry: [
        for (final point in (json['geometry'] as List? ?? const []))
          if (point is List && point.length >= 2 && point[0] is num && point[1] is num)
            (lat: (point[0] as num).toDouble(), lon: (point[1] as num).toDouble()),
      ],
    );
  }

  final int zoneId;
  final double distanceKm;
  final int durationMin;
  final double totalWeightKg;
  final bool approximate;
  final String? source;
  final double? startLat;
  final double? startLon;
  final List<RouteStop> stops;
  final List<({double lat, double lon})> geometry;
}

class CompletedZone {
  CompletedZone({
    required this.id,
    required this.requestCount,
    required this.totalWeightKg,
    required this.co2SavedKg,
    this.actualWeightKg,
    this.completedAt,
  });

  factory CompletedZone.fromJson(Map<String, dynamic> json) => CompletedZone(
        id: json['id'] as int,
        requestCount: (json['request_count'] as num?)?.toInt() ?? 0,
        totalWeightKg: _num(json['total_weight_kg']),
        actualWeightKg: _numOrNull(json['actual_weight_kg']),
        co2SavedKg: _num(json['co2_saved_kg']),
        completedAt: _date(json['completed_at']),
      );

  final int id;
  final int requestCount;
  final double totalWeightKg;
  final double? actualWeightKg;
  final double co2SavedKg;
  final DateTime? completedAt;

  double get weightKg => actualWeightKg ?? totalWeightKg;
}

class EsgReport {
  EsgReport({required this.totalRecycledKg, required this.co2SavedKg, required this.equivalentTrees});

  factory EsgReport.fromJson(Map<String, dynamic> json) => EsgReport(
        totalRecycledKg: _num(json['total_recycled_kg']),
        co2SavedKg: _num(json['co2_saved_kg']),
        equivalentTrees: _num(json['equivalent_trees']),
      );

  final double totalRecycledKg;
  final double co2SavedKg;
  final double equivalentTrees;
}

class AdminUser {
  AdminUser({
    required this.id,
    required this.email,
    required this.role,
    required this.isActive,
    required this.isApproved,
    this.companyName,
    this.telegramLinked = false,
    this.createdAt,
  });

  factory AdminUser.fromJson(Map<String, dynamic> json) => AdminUser(
        id: json['id'] as int,
        email: json['email'] as String,
        role: json['role'] as String,
        isActive: json['is_active'] == true,
        isApproved: json['is_approved'] == true,
        companyName: _text(json['company_name']),
        telegramLinked: json['telegram_linked'] == true,
        createdAt: _date(json['created_at']),
      );

  final int id;
  final String email;
  final String role;
  final bool isActive;
  final bool isApproved;
  final String? companyName;
  final bool telegramLinked;
  final DateTime? createdAt;

  bool get awaitingApproval => role == 'recycler' && !isApproved && isActive;
}
