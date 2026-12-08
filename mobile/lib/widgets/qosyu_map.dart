import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:latlong2/latlong.dart';

import '../config.dart';

/// OpenStreetMap map used across the app (the site uses the same tiles).
class QosyuMap extends StatelessWidget {
  const QosyuMap({
    super.key,
    this.center = const LatLng(atyrauLat, atyrauLon),
    this.zoom = 13,
    this.fitPoints = const [],
    this.layers = const [],
    this.onTap,
    this.controller,
  });

  final LatLng center;
  final double zoom;

  /// When there are two or more points, the map opens showing all of them.
  final List<LatLng> fitPoints;
  final List<Widget> layers;
  final ValueChanged<LatLng>? onTap;
  final MapController? controller;

  @override
  Widget build(BuildContext context) {
    final tap = onTap;
    return FlutterMap(
      mapController: controller,
      options: MapOptions(
        initialCenter: center,
        initialZoom: zoom,
        initialCameraFit: fitPoints.length >= 2
            ? CameraFit.coordinates(coordinates: fitPoints, padding: const EdgeInsets.all(40), maxZoom: 16)
            : null,
        interactionOptions: const InteractionOptions(flags: InteractiveFlag.all & ~InteractiveFlag.rotate),
        onTap: tap == null ? null : (_, point) => tap(point),
      ),
      children: [
        TileLayer(
          urlTemplate: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
          userAgentPackageName: appPackage,
        ),
        ...layers,
        const SimpleAttributionWidget(source: Text('OpenStreetMap')),
      ],
    );
  }
}
