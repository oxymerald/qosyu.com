import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../l10n/strings.dart';
import '../../models/models.dart';
import '../../state/session.dart';
import '../../theme.dart';
import '../../widgets/common.dart';
import 'create_request_screen.dart';

/// Business: own requests with the status and time of every step.
class RequestsScreen extends StatefulWidget {
  const RequestsScreen({super.key});

  @override
  State<RequestsScreen> createState() => _RequestsScreenState();
}

class _RequestsScreenState extends State<RequestsScreen> {
  final _loader = GlobalKey<LoaderState<List<WasteRequest>>>();

  Future<void> _create() async {
    final created = await Navigator.of(context)
        .push<bool>(MaterialPageRoute(builder: (_) => const CreateRequestScreen()));
    if (created == true) await _loader.currentState?.reload();
  }

  @override
  Widget build(BuildContext context) {
    final s = S.of(context);
    final api = context.read<SessionStore>().api;
    return Scaffold(
      appBar: AppBar(title: Text(s.t('requests.title'))),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _create,
        icon: const Icon(Icons.add),
        label: Text(s.t('requests.new')),
      ),
      body: Loader<List<WasteRequest>>(
        key: _loader,
        load: api.myRequests,
        builder: (context, items, reload) => RefreshIndicator(
          onRefresh: reload,
          child: items.isEmpty
              ? EmptyState(icon: Icons.inventory_2_outlined, text: s.t('requests.empty'))
              : ListView.builder(
                  physics: const AlwaysScrollableScrollPhysics(),
                  padding: const EdgeInsets.only(top: 8, bottom: 96),
                  itemCount: items.length,
                  itemBuilder: (context, index) => RequestCard(request: items[index], onChanged: reload),
                ),
        ),
      ),
    );
  }
}

class RequestCard extends StatelessWidget {
  const RequestCard({super.key, required this.request, required this.onChanged});

  final WasteRequest request;
  final Future<void> Function() onChanged;

  Future<void> _cancel(BuildContext context) async {
    final s = S.of(context);
    final api = context.read<SessionStore>().api;
    if (!await confirmAction(context, s.t('requests.cancelTitle', {'id': request.id}),
        confirmLabel: s.t('requests.cancel'))) {
      return;
    }
    if (!context.mounted) return;
    if (await runAction(context, () => api.cancelRequest(request.id), success: s.t('requests.cancelled'))) {
      await onChanged();
    }
  }

  Future<void> _confirm(BuildContext context) async {
    final s = S.of(context);
    final api = context.read<SessionStore>().api;
    if (await runAction(context, () => api.confirmPickup(request.id), success: s.t('requests.confirmed'))) {
      await onChanged();
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = S.of(context);
    final r = request;
    final steps = <(String, DateTime?)>[
      (s.t('step.created'), r.createdAt),
      (s.t('step.assigned'), r.assignedAt),
      (s.t('step.collected'), r.collectedAt),
      (s.t('step.verified'), r.verifiedAt),
    ];
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Icon(wasteIcon(r.wasteType), color: QosyuColors.wine),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                '#${r.id} · ${s.t('waste.${r.wasteType}')} · ${formatKg(s, r.effectiveWeightKg)}',
                style: const TextStyle(fontWeight: FontWeight.w600),
              ),
            ),
            StatusChip(status: r.status),
          ]),
          if (r.actualWeightKg != null)
            Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text(s.t('requests.weighed', {'declared': formatKg(s, r.weightKg)}),
                  style: const TextStyle(color: QosyuColors.muted, fontSize: 13)),
            ),
          if (r.address != null) Padding(padding: const EdgeInsets.only(top: 6), child: Text(r.address!)),
          if (r.pickupFrom != null)
            Text('${s.t('requests.window')}: ${r.pickupFrom}–${r.pickupTo}',
                style: const TextStyle(color: QosyuColors.muted, fontSize: 13)),
          const SizedBox(height: 8),
          for (final (label, time) in steps)
            if (time != null)
              Padding(
                padding: const EdgeInsets.only(top: 2),
                child: Row(children: [
                  const Icon(Icons.check_circle, size: 16, color: QosyuColors.ok),
                  const SizedBox(width: 6),
                  Expanded(child: Text(label, style: const TextStyle(fontSize: 13))),
                  Text(formatDateTime(time), style: const TextStyle(fontSize: 13, color: QosyuColors.muted)),
                ]),
              ),
          if (r.canCancel || r.canConfirm) const SizedBox(height: 10),
          if (r.canConfirm)
            FilledButton.icon(
              onPressed: () => _confirm(context),
              icon: const Icon(Icons.verified),
              label: Text(s.t('requests.confirm')),
            ),
          if (r.canCancel)
            Align(
              alignment: Alignment.centerRight,
              child: TextButton.icon(
                onPressed: () => _cancel(context),
                icon: const Icon(Icons.close),
                label: Text(s.t('requests.cancel')),
              ),
            ),
        ]),
      ),
    );
  }
}
