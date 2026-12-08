import 'package:flutter_test/flutter_test.dart';
import 'package:qosyu/models/models.dart';

void main() {
  test('request parses step times, pickup window and actual weight', () {
    final request = WasteRequest.fromJson({
      'id': 12,
      'sme_id': 3,
      'waste_type': 'cardboard',
      'weight_kg': 20,
      'actual_weight_kg': 24.5,
      'latitude': 47.1,
      'longitude': 51.9,
      'address': '',
      'pickup_note': 'вход со двора',
      'pickup_from': '09:00',
      'pickup_to': '12:00',
      'status': 'collected',
      'created_at': '2026-12-01T09:00:00+00:00',
      'assigned_at': '2026-12-01T11:00:00Z',
      'collected_at': null,
      'verified_at': null,
    });
    expect(request.effectiveWeightKg, 24.5);
    expect(request.address, isNull);
    expect(request.pickupFrom, '09:00');
    expect(request.assignedAt!.toUtc(), DateTime.utc(2026, 12, 1, 11));
    expect(request.collectedAt, isNull);
    expect(request.canConfirm, isTrue);
    expect(request.canCancel, isFalse);
  });

  test('route keeps stop order, builds the 2GIS link and skips bad geometry', () {
    final plan = RoutePlan.fromJson({
      'zone_id': 5,
      'source': 'qosyu_p',
      'approximate': true,
      'start': {'lat': 47.0, 'lon': 51.8},
      'distance_km': 8.4,
      'duration_min': 41,
      'total_weight_kg': 90,
      'stops': [
        {'order': 1, 'request_id': 4, 'lat': 47.12, 'lon': 51.88, 'waste_type': 'glass', 'weight_kg': 15, 'planned_at': '09:12'},
        {'order': 2, 'request_id': 9, 'lat': 47.13, 'lon': 51.89, 'waste_type': 'cardboard', 'weight_kg': 30},
      ],
      'geometry': [
        [47.0, 51.8],
        [47.12, 51.88],
        ['bad'],
        [47.13, 51.89],
      ],
    });
    expect(plan.stops.map((s) => s.requestId), [4, 9]);
    expect(plan.stops.first.plannedAt, '09:12');
    expect(plan.stops.first.twoGisUrl.toString(), 'https://2gis.kz/routeSearch/rsType/car/to/51.88,47.12');
    expect(plan.geometry.length, 3);
    expect(plan.startLat, 47.0);
  });

  test('user roles and approval', () {
    final recycler = User.fromJson({'id': 2, 'email': 'r@x.kz', 'role': 'recycler', 'is_approved': false});
    expect(recycler.awaitingApproval, isTrue);
    expect(recycler.displayName, 'r@x.kz');
    final zone = Zone.fromJson({
      'id': 1, 'centroid_lat': 47.1, 'centroid_lon': 51.9, 'total_weight_kg': 40, 'request_count': 3,
      'status': 'open', 'optimized_route': {'source': 'qosyu_p'},
    });
    expect(zone.plannedByModel, isTrue);
    expect(zone.isOpen, isTrue);
  });
}
