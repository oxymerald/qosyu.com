import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../l10n/strings.dart';
import '../models/models.dart';
import '../state/session.dart';
import 'admin/metrics_screen.dart';
import 'admin/users_screen.dart';
import 'profile_screen.dart';
import 'recycler/history_screen.dart';
import 'recycler/pending_approval_screen.dart';
import 'recycler/zones_screen.dart';
import 'sme/esg_screen.dart';
import 'sme/requests_screen.dart';

typedef _Tab = ({IconData icon, String label, Widget page});

/// Bottom navigation; every role has its own set of tabs.
class HomeShell extends StatefulWidget {
  const HomeShell({super.key});

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  int _index = 0;

  List<_Tab> _tabsFor(User user, S s) {
    final profile = (icon: Icons.person_outline, label: s.t('tab.profile'), page: const ProfileScreen());
    if (user.isAdmin) {
      return [
        (icon: Icons.people_outline, label: s.t('tab.users'), page: const UsersScreen()),
        (icon: Icons.insights_outlined, label: s.t('tab.metrics'), page: const MetricsScreen()),
        (icon: Icons.map_outlined, label: s.t('tab.zones'), page: const ZonesScreen()),
        profile,
      ];
    }
    if (user.awaitingApproval) {
      return [
        (icon: Icons.hourglass_top, label: s.t('tab.status'), page: const PendingApprovalScreen()),
        profile,
      ];
    }
    if (user.isRecycler) {
      return [
        (icon: Icons.map_outlined, label: s.t('tab.zones'), page: const ZonesScreen()),
        (icon: Icons.history, label: s.t('tab.history'), page: const HistoryScreen()),
        profile,
      ];
    }
    return [
      (icon: Icons.inventory_2_outlined, label: s.t('tab.requests'), page: const RequestsScreen()),
      (icon: Icons.eco_outlined, label: s.t('tab.esg'), page: const EsgScreen()),
      profile,
    ];
  }

  @override
  Widget build(BuildContext context) {
    final s = S.of(context);
    final user = context.watch<SessionStore>().user!;
    final tabs = _tabsFor(user, s);
    final index = _index < tabs.length ? _index : 0;
    return Scaffold(
      // Keyed by role and approval, so the tabs start fresh when the account changes.
      body: IndexedStack(
        key: ValueKey('${user.id}-${user.role}-${user.awaitingApproval}'),
        index: index,
        children: [for (final tab in tabs) tab.page],
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: index,
        onDestinationSelected: (value) => setState(() => _index = value),
        destinations: [
          for (final tab in tabs) NavigationDestination(icon: Icon(tab.icon), label: tab.label),
        ],
      ),
    );
  }
}
