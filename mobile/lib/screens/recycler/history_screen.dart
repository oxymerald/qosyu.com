import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../l10n/strings.dart';
import '../../models/models.dart';
import '../../state/session.dart';
import '../../widgets/common.dart';

/// Recycler: completed trips with weight and CO2.
class HistoryScreen extends StatelessWidget {
  const HistoryScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final s = S.of(context);
    final api = context.read<SessionStore>().api;
    return Scaffold(
      appBar: AppBar(title: Text(s.t('history.title'))),
      body: Loader<List<CompletedZone>>(
        load: api.completedZones,
        builder: (context, zones, reload) => RefreshIndicator(
          onRefresh: reload,
          child: zones.isEmpty
              ? EmptyState(icon: Icons.history, text: s.t('history.empty'))
              : ListView(
                  physics: const AlwaysScrollableScrollPhysics(),
                  padding: const EdgeInsets.symmetric(vertical: 8),
                  children: [
                    for (final zone in zones)
                      Card(
                        child: ListTile(
                          leading: const Icon(Icons.check_circle_outline),
                          title: Text(s.t('history.item', {
                            'id': zone.id,
                            'count': zone.requestCount,
                            'kg': formatKg(s, zone.weightKg),
                          })),
                          subtitle: Text([
                            if (zone.completedAt != null) formatDateTime(zone.completedAt!),
                            'CO₂: ${formatKg(s, zone.co2SavedKg)}',
                          ].join(' · ')),
                        ),
                      ),
                  ],
                ),
        ),
      ),
    );
  }
}
