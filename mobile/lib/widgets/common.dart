import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import '../api/api_client.dart';
import '../l10n/strings.dart';
import '../theme.dart';

// ---------- Text helpers ----------

/// 12, 12.5 — at most one decimal, no trailing ".0".
String formatNumber(num value) {
  final rounded = (value * 10).round() / 10;
  return rounded == rounded.roundToDouble() ? rounded.toInt().toString() : rounded.toStringAsFixed(1);
}

String formatKg(S s, num value) => '${formatNumber(value)} ${s.t('unit.kg')}';

String _two(int value) => value.toString().padLeft(2, '0');

String formatDateTime(DateTime value) =>
    '${_two(value.day)}.${_two(value.month)}.${value.year} ${_two(value.hour)}:${_two(value.minute)}';

/// A message for the user: network problems are translated, server errors are shown as sent.
String errorMessage(S s, Object error) {
  if (error is ApiException) {
    switch (error.kind) {
      case ApiErrorKind.offline:
        return s.t('error.offline');
      case ApiErrorKind.timeout:
        return s.t('error.timeout');
      case ApiErrorKind.server:
        if (error.status == 429) return s.t('error.tooMany');
        if ((error.status ?? 0) >= 500) return s.t('error.server');
        return error.message;
    }
  }
  return s.t('error.unknown');
}

IconData wasteIcon(String type) => switch (type) {
      'cardboard' => Icons.inventory_2_outlined,
      'plastic' => Icons.local_drink_outlined,
      'glass' => Icons.wine_bar_outlined,
      'metal' => Icons.hardware_outlined,
      _ => Icons.recycling,
    };

// ---------- Feedback ----------

void showMessage(ScaffoldMessengerState messenger, String text, {bool error = false}) {
  messenger
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(
      content: Text(text),
      backgroundColor: error ? QosyuColors.wineDark : null,
      behavior: SnackBarBehavior.floating,
    ));
}

/// Runs a server action and reports the result. Returns true when it succeeded.
Future<bool> runAction(BuildContext context, Future<void> Function() action, {String? success}) async {
  final s = S.of(context);
  final messenger = ScaffoldMessenger.of(context);
  try {
    await action();
    if (success != null) showMessage(messenger, success);
    return true;
  } catch (error) {
    showMessage(messenger, errorMessage(s, error), error: true);
    return false;
  }
}

Future<bool> confirmAction(BuildContext context, String title, {String? message, String? confirmLabel}) async {
  final s = S.of(context);
  final answer = await showDialog<bool>(
    context: context,
    builder: (context) => AlertDialog(
      title: Text(title),
      content: message == null ? null : Text(message),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context, false), child: Text(s.t('common.cancel'))),
        FilledButton(onPressed: () => Navigator.pop(context, true), child: Text(confirmLabel ?? s.t('common.ok'))),
      ],
    ),
  );
  return answer ?? false;
}

Future<void> openLink(BuildContext context, Uri url) async {
  final s = S.of(context);
  final messenger = ScaffoldMessenger.of(context);
  if (!await launchUrl(url, mode: LaunchMode.externalApplication)) {
    showMessage(messenger, s.t('error.cannotOpen'), error: true);
  }
}

// ---------- Loading ----------

/// Loads data once, shows a spinner, an error with "retry", or [builder].
/// Keep a GlobalKey<LoaderState<T>> to reload from outside.
class Loader<T> extends StatefulWidget {
  const Loader({super.key, required this.load, required this.builder});

  final Future<T> Function() load;
  final Widget Function(BuildContext context, T data, Future<void> Function() reload) builder;

  @override
  State<Loader<T>> createState() => LoaderState<T>();
}

class LoaderState<T> extends State<Loader<T>> {
  late T _data;
  bool _hasData = false;
  bool _loading = true;
  Object? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> reload() {
    setState(() {
      _error = null;
      _loading = !_hasData;
    });
    return _load();
  }

  Future<void> _load() async {
    try {
      final data = await widget.load();
      if (!mounted) return;
      setState(() {
        _data = data;
        _hasData = true;
        _loading = false;
      });
    } catch (error) {
      if (!mounted) return;
      // Data already on screen stays; the failed refresh is reported below it.
      if (_hasData) showMessage(ScaffoldMessenger.of(context), errorMessage(S.of(context), error), error: true);
      setState(() {
        _error = error;
        _loading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_loading) return const Center(child: CircularProgressIndicator());
    if (!_hasData) return ErrorPanel(error: _error ?? 'error', onRetry: reload);
    return widget.builder(context, _data, reload);
  }
}

class ErrorPanel extends StatelessWidget {
  const ErrorPanel({super.key, required this.error, required this.onRetry});

  final Object error;
  final Future<void> Function() onRetry;

  @override
  Widget build(BuildContext context) {
    final s = S.of(context);
    final offline = error is ApiException && (error as ApiException).kind != ApiErrorKind.server;
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(32),
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          Icon(offline ? Icons.wifi_off : Icons.error_outline, size: 48, color: QosyuColors.muted),
          const SizedBox(height: 16),
          Text(errorMessage(s, error), textAlign: TextAlign.center),
          const SizedBox(height: 16),
          FilledButton.icon(onPressed: onRetry, icon: const Icon(Icons.refresh), label: Text(s.t('common.retry'))),
        ]),
      ),
    );
  }
}

/// Empty list that still supports pull-to-refresh.
class EmptyState extends StatelessWidget {
  const EmptyState({super.key, required this.icon, required this.text});

  final IconData icon;
  final String text;

  @override
  Widget build(BuildContext context) => ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.all(32),
        children: [
          const SizedBox(height: 48),
          Icon(icon, size: 56, color: QosyuColors.muted),
          const SizedBox(height: 16),
          Text(text, textAlign: TextAlign.center, style: const TextStyle(color: QosyuColors.muted)),
        ],
      );
}

// ---------- Small pieces ----------

class StatusChip extends StatelessWidget {
  const StatusChip({super.key, required this.status});

  final String status;

  @override
  Widget build(BuildContext context) {
    final color = switch (status) {
      'pending' => QosyuColors.warn,
      'clustered' || 'open' => QosyuColors.muted,
      'assigned' || 'in_progress' => QosyuColors.wine,
      _ => QosyuColors.ok,
    };
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(20),
      ),
      child: Text(
        S.of(context).t('status.$status'),
        style: TextStyle(color: color, fontWeight: FontWeight.w600, fontSize: 12),
      ),
    );
  }
}

class StatTile extends StatelessWidget {
  const StatTile({super.key, required this.value, required this.caption});

  final String value;
  final String caption;

  @override
  Widget build(BuildContext context) => Card(
        margin: EdgeInsets.zero,
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              FittedBox(
                child: Text(value,
                    style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w700, color: QosyuColors.wineDark)),
              ),
              const SizedBox(height: 4),
              Text(caption, maxLines: 2, overflow: TextOverflow.ellipsis,
                  style: const TextStyle(color: QosyuColors.muted, fontSize: 13)),
            ],
          ),
        ),
      );
}

class SectionTitle extends StatelessWidget {
  const SectionTitle(this.text, {super.key});

  final String text;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(16, 20, 16, 6),
        child: Text(text, style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
      );
}

/// Round numbered pin for route stops.
class NumberPin extends StatelessWidget {
  const NumberPin(this.number, {super.key, this.size = 28});

  final int number;
  final double size;

  @override
  Widget build(BuildContext context) => Container(
        width: size,
        height: size,
        alignment: Alignment.center,
        decoration: BoxDecoration(
          color: QosyuColors.wine,
          shape: BoxShape.circle,
          border: Border.all(color: Colors.white, width: 2),
        ),
        child: Text('$number',
            style: TextStyle(color: Colors.white, fontWeight: FontWeight.w700, fontSize: size * 0.45)),
      );
}

class LanguagePicker extends StatelessWidget {
  const LanguagePicker({super.key, required this.value, required this.onChanged});

  final String value;
  final ValueChanged<String> onChanged;

  static const _labels = {'ru': 'Рус', 'kk': 'Қаз', 'en': 'Eng'};

  @override
  Widget build(BuildContext context) => SegmentedButton<String>(
        segments: [
          for (final lang in S.languages) ButtonSegment(value: lang, label: Text(_labels[lang] ?? lang)),
        ],
        selected: {value},
        showSelectedIcon: false,
        onSelectionChanged: (selection) => onChanged(selection.first),
      );
}
