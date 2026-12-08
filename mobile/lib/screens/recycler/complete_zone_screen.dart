import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../l10n/strings.dart';
import '../../models/models.dart';
import '../../state/session.dart';
import '../../theme.dart';
import '../../widgets/common.dart';

/// Finish a trip: the weighed mass of each point (empty = declared weight).
class CompleteZoneScreen extends StatefulWidget {
  const CompleteZoneScreen({super.key, required this.zoneId, required this.stops});

  final int zoneId;
  final List<RouteStop> stops;

  @override
  State<CompleteZoneScreen> createState() => _CompleteZoneScreenState();
}

class _CompleteZoneScreenState extends State<CompleteZoneScreen> {
  final _form = GlobalKey<FormState>();
  late final Map<int, TextEditingController> _weights = {
    for (final stop in widget.stops) stop.requestId: TextEditingController(),
  };
  bool _busy = false;

  @override
  void dispose() {
    for (final controller in _weights.values) {
      controller.dispose();
    }
    super.dispose();
  }

  double? _parse(String text) => double.tryParse(text.trim().replaceAll(',', '.'));

  Future<void> _submit() async {
    if (!_form.currentState!.validate()) return;
    final s = S.of(context);
    final api = context.read<SessionStore>().api;
    final navigator = Navigator.of(context);
    final weights = <int, double>{
      for (final entry in _weights.entries)
        if (_parse(entry.value.text) != null) entry.key: _parse(entry.value.text)!,
    };
    setState(() => _busy = true);
    final ok = await runAction(context, () => api.completeZone(widget.zoneId, weights), success: s.t('complete.done'));
    if (!mounted) return;
    setState(() => _busy = false);
    if (ok) navigator.pop(true);
  }

  @override
  Widget build(BuildContext context) {
    final s = S.of(context);
    return Scaffold(
      appBar: AppBar(title: Text(s.t('complete.title', {'id': widget.zoneId}))),
      body: Form(
        key: _form,
        child: ListView(padding: const EdgeInsets.all(16), children: [
          Text(s.t('complete.hint'), style: const TextStyle(color: QosyuColors.muted)),
          const SizedBox(height: 12),
          for (final stop in widget.stops)
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: TextFormField(
                controller: _weights[stop.requestId],
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: InputDecoration(
                  prefixIcon: Padding(padding: const EdgeInsets.all(10), child: NumberPin(stop.order, size: 26)),
                  labelText: stop.company ?? '#${stop.requestId}',
                  helperText: s.t('complete.declared', {'kg': formatKg(s, stop.weightKg)}),
                  suffixText: s.t('unit.kg'),
                ),
                validator: (value) {
                  if ((value ?? '').trim().isEmpty) return null;
                  final kg = _parse(value!);
                  return kg == null || kg <= 0 || kg > 50000 ? s.t('validate.weight') : null;
                },
              ),
            ),
          const SizedBox(height: 8),
          FilledButton(
            onPressed: _busy ? null : _submit,
            child: _busy
                ? const SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2))
                : Text(s.t('complete.submit')),
          ),
        ]),
      ),
    );
  }
}
