import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../l10n/strings.dart';
import '../../models/models.dart';
import '../../state/session.dart';
import '../../theme.dart';
import '../../widgets/common.dart';
import 'zone_screen.dart';

typedef _Zones = ({List<Zone> mine, List<Zone> open});

/// Recycler (and administrator): zones taken by me and zones still open.
class ZonesScreen extends StatefulWidget {
  const ZonesScreen({super.key});

  @override
  State<ZonesScreen> createState() => _ZonesScreenState();
}

class _ZonesScreenState extends State<ZonesScreen> {
  final _loader = GlobalKey<LoaderState<_Zones>>();
  bool _generating = false;

  Future<_Zones> _load() async {
    final session = context.read<SessionStore>();
    final api = session.api;
    final results = await Future.wait([
      session.user!.isRecycler ? api.myZones() : Future.value(<Zone>[]),
      api.openZones(),
    ]);
    return (mine: results[0], open: results[1]);
  }

  /// Groups waiting requests into zones on the server (model P, DBSCAN as fallback).
  Future<void> _generate() async {
    final api = context.read<SessionStore>().api;
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _generating = true);
    var message = '';
    final ok = await runAction(context, () async {
      message = await api.generateZones();
    });
    if (!mounted) return;
    setState(() => _generating = false);
    if (ok) {
      showMessage(messenger, message);
      await _loader.currentState?.reload();
    }
  }

  Future<void> _open(Zone zone, {required bool mine}) async {
    final changed = await Navigator.of(context)
        .push<bool>(MaterialPageRoute(builder: (_) => ZoneScreen(zone: zone, mine: mine)));
    if (changed == true) await _loader.currentState?.reload();
  }

  @override
  Widget build(BuildContext context) {
    final s = S.of(context);
    return Scaffold(
      appBar: AppBar(
        title: Text(s.t('zones.title')),
        actions: [
          TextButton.icon(
            onPressed: _generating ? null : _generate,
            icon: _generating
                ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                : const Icon(Icons.auto_awesome),
            label: Text(s.t('zones.generate')),
          ),
        ],
      ),
      body: Loader<_Zones>(
        key: _loader,
        load: _load,
        builder: (context, zones, reload) => RefreshIndicator(
          onRefresh: reload,
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.only(bottom: 24),
            children: [
              if (zones.mine.isNotEmpty) ...[
                SectionTitle(s.t('zones.mine')),
                for (final zone in zones.mine) ZoneTile(zone: zone, onTap: () => _open(zone, mine: true)),
              ],
              SectionTitle(s.t('zones.open')),
              if (zones.open.isEmpty)
                Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 16),
                  child: Text(s.t('zones.noneOpen'), style: const TextStyle(color: QosyuColors.muted)),
                ),
              for (final zone in zones.open) ZoneTile(zone: zone, onTap: () => _open(zone, mine: false)),
            ],
          ),
        ),
      ),
    );
  }
}

class ZoneTile extends StatelessWidget {
  const ZoneTile({super.key, required this.zone, required this.onTap});

  final Zone zone;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final s = S.of(context);
    return Card(
      child: ListTile(
        onTap: onTap,
        leading: CircleAvatar(
          backgroundColor: QosyuColors.wine,
          foregroundColor: Colors.white,
          child: Text('${zone.id}'),
        ),
        title: Text(s.t('zones.summary', {'count': zone.requestCount, 'kg': formatKg(s, zone.totalWeightKg)})),
        subtitle: Text(s.t(zone.plannedByModel ? 'zones.byModel' : 'zones.byDbscan')),
        trailing: const Icon(Icons.chevron_right),
      ),
    );
  }
}
