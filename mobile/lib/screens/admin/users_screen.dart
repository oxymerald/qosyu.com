import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../l10n/strings.dart';
import '../../models/models.dart';
import '../../state/session.dart';
import '../../theme.dart';
import '../../widgets/common.dart';

/// Administrator: find users, approve recyclers, block and unblock accounts.
class UsersScreen extends StatefulWidget {
  const UsersScreen({super.key});

  @override
  State<UsersScreen> createState() => _UsersScreenState();
}

class _UsersScreenState extends State<UsersScreen> {
  final _search = TextEditingController();
  String _query = '';
  bool _onlyWaiting = false;

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  Future<void> _moderate(AdminUser user, Future<void> Function() reload, {bool? isActive, bool? isApproved}) async {
    final s = S.of(context);
    final api = context.read<SessionStore>().api;
    final ok = await runAction(
      context,
      () => api.moderateUser(user.id, isActive: isActive, isApproved: isApproved),
      success: s.t('users.saved'),
    );
    if (ok) await reload();
  }

  @override
  Widget build(BuildContext context) {
    final s = S.of(context);
    final api = context.read<SessionStore>().api;
    return Scaffold(
      appBar: AppBar(title: Text(s.t('users.title'))),
      body: Column(children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
          child: TextField(
            controller: _search,
            textInputAction: TextInputAction.search,
            onSubmitted: (value) => setState(() => _query = value.trim()),
            decoration: InputDecoration(
              prefixIcon: const Icon(Icons.search),
              hintText: s.t('users.search'),
              isDense: true,
            ),
          ),
        ),
        Align(
          alignment: Alignment.centerLeft,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16),
            child: FilterChip(
              label: Text(s.t('users.onlyWaiting')),
              selected: _onlyWaiting,
              onSelected: (value) => setState(() => _onlyWaiting = value),
            ),
          ),
        ),
        Expanded(
          child: Loader<List<AdminUser>>(
            key: ValueKey(_query),
            load: () => api.adminUsers(search: _query),
            builder: (context, users, reload) {
              final shown = _onlyWaiting ? users.where((u) => u.awaitingApproval).toList() : users;
              return RefreshIndicator(
                onRefresh: reload,
                child: shown.isEmpty
                    ? EmptyState(icon: Icons.people_outline, text: s.t('users.empty'))
                    : ListView(
                        physics: const AlwaysScrollableScrollPhysics(),
                        padding: const EdgeInsets.only(bottom: 24),
                        children: [for (final user in shown) _userCard(context, user, reload)],
                      ),
              );
            },
          ),
        ),
      ]),
    );
  }

  Widget _userCard(BuildContext context, AdminUser user, Future<void> Function() reload) {
    final s = S.of(context);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(user.companyName ?? user.email, style: const TextStyle(fontWeight: FontWeight.w600)),
          Text('${s.t('role.${user.role}')} · ${user.email}',
              style: const TextStyle(color: QosyuColors.muted, fontSize: 13)),
          const SizedBox(height: 6),
          Wrap(spacing: 6, children: [
            if (!user.isActive) _Badge(s.t('users.blocked'), QosyuColors.wineDark),
            if (user.awaitingApproval) _Badge(s.t('users.waiting'), QosyuColors.warn),
            if (user.role == 'recycler' && user.isApproved) _Badge(s.t('users.approved'), QosyuColors.ok),
            if (user.telegramLinked) const _Badge('Telegram', QosyuColors.muted),
          ]),
          if (user.role != 'admin')
            Align(
              alignment: Alignment.centerRight,
              child: Wrap(spacing: 8, children: [
                if (user.role == 'recycler')
                  user.isApproved
                      ? OutlinedButton(
                          onPressed: () => _moderate(user, reload, isApproved: false),
                          child: Text(s.t('users.revoke')),
                        )
                      : FilledButton(
                          onPressed: () => _moderate(user, reload, isApproved: true),
                          child: Text(s.t('users.approve')),
                        ),
                OutlinedButton(
                  onPressed: () => _moderate(user, reload, isActive: !user.isActive),
                  child: Text(s.t(user.isActive ? 'users.block' : 'users.unblock')),
                ),
              ]),
            ),
        ]),
      ),
    );
  }
}

class _Badge extends StatelessWidget {
  const _Badge(this.text, this.color);

  final String text;
  final Color color;

  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
        decoration: BoxDecoration(color: color.withValues(alpha: 0.12), borderRadius: BorderRadius.circular(12)),
        child: Text(text, style: TextStyle(color: color, fontSize: 12, fontWeight: FontWeight.w600)),
      );
}
