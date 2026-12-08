import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../l10n/strings.dart';
import '../../models/models.dart';
import '../../state/session.dart';
import '../../theme.dart';
import '../../widgets/common.dart';

/// Business: how much was handed over for recycling and the CO2 it saved.
class EsgScreen extends StatelessWidget {
  const EsgScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final s = S.of(context);
    final api = context.read<SessionStore>().api;
    return Scaffold(
      appBar: AppBar(title: Text(s.t('esg.title'))),
      body: Loader<EsgReport>(
        load: api.esg,
        builder: (context, report, reload) => RefreshIndicator(
          onRefresh: reload,
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.all(16),
            children: [
              SizedBox(
                height: 110,
                child: StatTile(value: formatKg(s, report.totalRecycledKg), caption: s.t('esg.recycled')),
              ),
              const SizedBox(height: 12),
              Row(children: [
                Expanded(
                  child: SizedBox(
                    height: 110,
                    child: StatTile(value: formatKg(s, report.co2SavedKg), caption: s.t('esg.co2')),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: SizedBox(
                    height: 110,
                    child: StatTile(value: formatNumber(report.equivalentTrees), caption: s.t('esg.trees')),
                  ),
                ),
              ]),
              const SizedBox(height: 16),
              Text(s.t('esg.note'), style: const TextStyle(color: QosyuColors.muted, fontSize: 13)),
            ],
          ),
        ),
      ),
    );
  }
}
