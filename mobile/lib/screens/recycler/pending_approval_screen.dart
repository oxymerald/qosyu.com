import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../l10n/strings.dart';
import '../../state/session.dart';
import '../../theme.dart';
import '../../widgets/common.dart';

/// A new recycler account waits for an administrator before it sees requests and addresses.
class PendingApprovalScreen extends StatefulWidget {
  const PendingApprovalScreen({super.key});

  @override
  State<PendingApprovalScreen> createState() => _PendingApprovalScreenState();
}

class _PendingApprovalScreenState extends State<PendingApprovalScreen> {
  bool _busy = false;

  Future<void> _check() async {
    final s = S.of(context);
    final session = context.read<SessionStore>();
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _busy = true);
    final ok = await runAction(context, session.refreshUser);
    if (!mounted) return;
    setState(() => _busy = false);
    if (ok && (session.user?.awaitingApproval ?? false)) showMessage(messenger, s.t('pending.still'));
  }

  @override
  Widget build(BuildContext context) {
    final s = S.of(context);
    return Scaffold(
      appBar: AppBar(title: Text(s.t('pending.title'))),
      body: Center(
        child: Padding(
          padding: const EdgeInsets.all(32),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            const Icon(Icons.hourglass_top, size: 64, color: QosyuColors.wine),
            const SizedBox(height: 16),
            Text(s.t('pending.text'), textAlign: TextAlign.center),
            const SizedBox(height: 24),
            FilledButton.icon(
              onPressed: _busy ? null : _check,
              icon: const Icon(Icons.refresh),
              label: Text(s.t('pending.check')),
            ),
          ]),
        ),
      ),
    );
  }
}
