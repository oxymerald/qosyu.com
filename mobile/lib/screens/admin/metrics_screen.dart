import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../l10n/strings.dart';
import '../../state/session.dart';
import '../../theme.dart';
import '../../widgets/common.dart';

/// Administrator: the pilot figures for the last 30 days (GET /admin/pilot-metrics).
class MetricsScreen extends StatelessWidget {
  const MetricsScreen({super.key});

  /// metrics['trips']['kg_mean'] etc.; null when missing.
  static num? _value(Map<String, dynamic> metrics, List<String> path) {
    Object? node = metrics;
    for (final key in path) {
      if (node is! Map) return null;
      node = node[key];
    }
    return node is num ? node : null;
  }

  @override
  Widget build(BuildContext context) {
    final s = S.of(context);
    final api = context.read<SessionStore>().api;
    return Scaffold(
      appBar: AppBar(title: Text(s.t('metrics.title'))),
      body: Loader<Map<String, dynamic>>(
        load: () => api.pilotMetrics(days: 30),
        builder: (context, m, reload) {
          String show(List<String> path, [String suffix = '']) {
            final value = _value(m, path);
            return value == null ? '—' : '${formatNumber(value)}$suffix';
          }

          final tiles = <(String, String)>[
            (show(['requests', 'created']), s.t('metrics.requests')),
            (show(['requests', 'collected']), s.t('metrics.collected')),
            (show(['requests', 'confirmation_rate_pct'], '%'), s.t('metrics.confirmed')),
            (show(['kg_collected']), s.t('metrics.kg')),
            (show(['trips', 'count']), s.t('metrics.trips')),
            (show(['trips', 'kg_mean']), s.t('metrics.kgPerTrip')),
            (show(['trips', 'km_mean']), s.t('metrics.kmPerTrip')),
            (show(['trips', 'kg_per_km']), s.t('metrics.kgPerKm')),
            (show(['wait_hours', 'to_pickup', 'median']), s.t('metrics.waitPickup')),
            (show(['businesses', 'repeat_rate_pct'], '%'), s.t('metrics.repeat')),
            (show(['routing', 'saved_vs_b1_pct'], '%'), s.t('metrics.savingB1')),
            (show(['routing', 'saved_vs_b0_pct'], '%'), s.t('metrics.savingB0')),
          ];
          return RefreshIndicator(
            onRefresh: reload,
            child: ListView(
              physics: const AlwaysScrollableScrollPhysics(),
              padding: const EdgeInsets.all(16),
              children: [
                GridView.count(
                  crossAxisCount: 2,
                  shrinkWrap: true,
                  physics: const NeverScrollableScrollPhysics(),
                  mainAxisSpacing: 12,
                  crossAxisSpacing: 12,
                  childAspectRatio: 1.6,
                  children: [for (final (value, caption) in tiles) StatTile(value: value, caption: caption)],
                ),
                const SizedBox(height: 16),
                Text('${s.t('metrics.note')} ${m['routing_model'] ?? ''}',
                    style: const TextStyle(color: QosyuColors.muted, fontSize: 13)),
              ],
            ),
          );
        },
      ),
    );
  }
}
