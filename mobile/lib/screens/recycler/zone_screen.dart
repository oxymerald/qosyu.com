import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:latlong2/latlong.dart';
import 'package:provider/provider.dart';

import '../../l10n/strings.dart';
import '../../models/models.dart';
import '../../state/session.dart';
import '../../theme.dart';
import '../../widgets/common.dart';
import '../../widgets/qosyu_map.dart';
import 'complete_zone_screen.dart';

/// One zone: the route on the map, stops in order, and take / release / complete.
/// Pops `true` when the zone changed, so the list reloads.
class ZoneScreen extends StatefulWidget {
  const ZoneScreen({super.key, required this.zone, required this.mine});

  final Zone zone;
  final bool mine;

  @override
  State<ZoneScreen> createState() => _ZoneScreenState();
}

class _ZoneScreenState extends State<ZoneScreen> {
  bool _busy = false;

  Future<void> _act(Future<void> Function() action, String success) async {
    final navigator = Navigator.of(context);
    setState(() => _busy = true);
    final ok = await runAction(context, action, success: success);
    if (!mounted) return;
    setState(() => _busy = false);
    if (ok) navigator.pop(true);
  }

  Future<void> _release() async {
    final s = S.of(context);
    final api = context.read<SessionStore>().api;
    if (!await confirmAction(context, s.t('zone.releaseTitle'),
        message: s.t('zone.releaseText'), confirmLabel: s.t('zone.release'))) {
      return;
    }
    if (!mounted) return;
    await _act(() => api.releaseZone(widget.zone.id), s.t('zone.released'));
  }

  Future<void> _complete(RoutePlan plan) async {
    final navigator = Navigator.of(context);
    final done = await navigator.push<bool>(
      MaterialPageRoute(builder: (_) => CompleteZoneScreen(zoneId: widget.zone.id, stops: plan.stops)),
    );
    if (done == true && mounted) navigator.pop(true);
  }

  @override
  Widget build(BuildContext context) {
    final s = S.of(context);
    final session = context.read<SessionStore>();
    final api = session.api;
    final isRecycler = session.user?.isRecycler ?? false;
    return Scaffold(
      appBar: AppBar(title: Text(s.t('zone.title', {'id': widget.zone.id}))),
      body: Loader<RoutePlan>(
        load: () => api.zoneRoute(widget.zone.id),
        builder: (context, plan, reload) {
          final stopPoints = [for (final stop in plan.stops) LatLng(stop.lat, stop.lon)];
          final line = [for (final p in plan.geometry) LatLng(p.lat, p.lon)];
          return Column(children: [
            SizedBox(
              height: 280,
              child: QosyuMap(
                center: stopPoints.isNotEmpty
                    ? stopPoints.first
                    : LatLng(widget.zone.centroidLat, widget.zone.centroidLon),
                zoom: 14,
                fitPoints: line.length >= 2 ? line : stopPoints,
                layers: [
                  if (line.length >= 2)
                    PolylineLayer(polylines: [Polyline(points: line, strokeWidth: 4, color: QosyuColors.wine)]),
                  MarkerLayer(markers: [
                    if (plan.startLat != null && plan.startLon != null)
                      Marker(
                        point: LatLng(plan.startLat!, plan.startLon!),
                        width: 30,
                        height: 30,
                        child: const Icon(Icons.warehouse, color: QosyuColors.wineDark),
                      ),
                    for (final stop in plan.stops)
                      Marker(point: LatLng(stop.lat, stop.lon), width: 28, height: 28, child: NumberPin(stop.order)),
                  ]),
                ],
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
              child: Row(children: [
                Expanded(child: _Fact(value: '${formatNumber(plan.distanceKm)} ${s.t('unit.km')}', caption: s.t('zone.distance'))),
                Expanded(child: _Fact(value: '${plan.durationMin} ${s.t('unit.min')}', caption: s.t('zone.duration'))),
                Expanded(child: _Fact(value: formatKg(s, plan.totalWeightKg), caption: s.t('zone.weight'))),
              ]),
            ),
            if (plan.approximate)
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 16),
                child: Text(s.t('zone.approximate'), style: const TextStyle(color: QosyuColors.muted, fontSize: 12)),
              ),
            const Divider(),
            Expanded(
              child: ListView.separated(
                itemCount: plan.stops.length,
                separatorBuilder: (_, __) => const Divider(height: 1),
                itemBuilder: (context, index) => _StopTile(stop: plan.stops[index]),
              ),
            ),
            SafeArea(
              top: false,
              child: Padding(
                padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
                child: widget.mine
                    ? Row(children: [
                        Expanded(
                          child: OutlinedButton(
                            onPressed: _busy ? null : _release,
                            child: Text(s.t('zone.release')),
                          ),
                        ),
                        const SizedBox(width: 12),
                        Expanded(
                          flex: 2,
                          child: FilledButton(
                            onPressed: _busy ? null : () => _complete(plan),
                            child: Text(s.t('zone.complete')),
                          ),
                        ),
                      ])
                    : isRecycler
                        ? SizedBox(
                            width: double.infinity,
                            child: FilledButton(
                              onPressed: _busy
                                  ? null
                                  : () => _act(() => api.assignZone(widget.zone.id), s.t('zone.taken')),
                              child: Text(s.t('zone.take')),
                            ),
                          )
                        : const SizedBox.shrink(),
              ),
            ),
          ]);
        },
      ),
    );
  }
}

class _Fact extends StatelessWidget {
  const _Fact({required this.value, required this.caption});

  final String value;
  final String caption;

  @override
  Widget build(BuildContext context) => Column(children: [
        Text(value, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16)),
        Text(caption, style: const TextStyle(color: QosyuColors.muted, fontSize: 12)),
      ]);
}

class _StopTile extends StatelessWidget {
  const _StopTile({required this.stop});

  final RouteStop stop;

  @override
  Widget build(BuildContext context) {
    final s = S.of(context);
    final lines = <String>[
      '${s.t('waste.${stop.wasteType}')} · ${formatKg(s, stop.weightKg)}',
      if (stop.address != null) stop.address!,
      if (stop.pickupFrom != null) '${s.t('requests.window')}: ${stop.pickupFrom}–${stop.pickupTo}',
      if (stop.plannedAt != null) '${s.t('zone.planned')}: ${stop.plannedAt}',
      if (stop.pickupNote != null) stop.pickupNote!,
    ];
    return ListTile(
      leading: NumberPin(stop.order, size: 32),
      title: Text(stop.company ?? '#${stop.requestId}'),
      subtitle: Text(lines.join('\n')),
      isThreeLine: lines.length > 1,
      trailing: IconButton(
        tooltip: s.t('zone.open2gis'),
        icon: const Icon(Icons.directions, color: QosyuColors.wine),
        onPressed: () => openLink(context, stop.twoGisUrl),
      ),
    );
  }
}
