import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../config.dart';
import '../l10n/strings.dart';
import '../state/session.dart';
import '../theme.dart';
import '../widgets/common.dart';

class ProfileScreen extends StatefulWidget {
  const ProfileScreen({super.key});

  @override
  State<ProfileScreen> createState() => _ProfileScreenState();
}

class _ProfileScreenState extends State<ProfileScreen> {
  bool _linking = false;

  /// Opens the bot with a one-time code: t.me/<bot>?start=<code> links the account at once.
  Future<void> _linkTelegram() async {
    final s = S.of(context);
    final api = context.read<SessionStore>().api;
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _linking = true);
    try {
      final features = await api.features();
      final bot = features['telegram_bot'] as String?;
      if (bot == null || bot.isEmpty) {
        showMessage(messenger, s.t('profile.telegramOff'), error: true);
        return;
      }
      final code = await api.telegramLinkCode();
      if (!mounted) return;
      await openLink(context, Uri.https('t.me', '/$bot', {'start': code}));
      showMessage(messenger, s.t('profile.telegramOpened'));
    } catch (error) {
      showMessage(messenger, errorMessage(s, error), error: true);
    } finally {
      if (mounted) setState(() => _linking = false);
    }
  }

  Future<void> _logout() async {
    final s = S.of(context);
    final session = context.read<SessionStore>();
    if (await confirmAction(context, s.t('profile.logoutConfirm'), confirmLabel: s.t('profile.logout'))) {
      await session.logout();
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = S.of(context);
    final session = context.watch<SessionStore>();
    final user = session.user!;
    return Scaffold(
      appBar: AppBar(
        title: Text(s.t('profile.title')),
        actions: [
          IconButton(
            tooltip: s.t('common.refresh'),
            icon: const Icon(Icons.refresh),
            onPressed: () => runAction(context, session.refreshUser),
          ),
        ],
      ),
      body: ListView(padding: const EdgeInsets.symmetric(vertical: 8), children: [
        Card(
          child: ListTile(
            leading: const CircleAvatar(
              backgroundColor: QosyuColors.wine,
              foregroundColor: Colors.white,
              child: Icon(Icons.person),
            ),
            title: Text(user.displayName, style: const TextStyle(fontWeight: FontWeight.w600)),
            subtitle: Text('${s.t('role.${user.role}')} · ${user.email}'),
          ),
        ),
        SectionTitle(s.t('profile.language')),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16),
          child: LanguagePicker(value: session.locale.languageCode, onChanged: session.setLanguage),
        ),
        SectionTitle('Telegram'),
        Card(
          child: user.telegramLinked
              ? ListTile(
                  leading: const Icon(Icons.check_circle, color: QosyuColors.ok),
                  title: Text(s.t('profile.telegramLinked')),
                )
              : ListTile(
                  leading: const Icon(Icons.send),
                  title: Text(s.t('profile.telegramLink')),
                  subtitle: Text(s.t('profile.telegramHint')),
                  trailing: _linking
                      ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                      : const Icon(Icons.chevron_right),
                  onTap: _linking ? null : _linkTelegram,
                ),
        ),
        const SizedBox(height: 8),
        ListTile(
          leading: const Icon(Icons.language),
          title: Text(s.t('profile.site')),
          onTap: () => openLink(context, Uri.parse(siteUrl)),
        ),
        ListTile(
          leading: const Icon(Icons.privacy_tip_outlined),
          title: Text(s.t('profile.privacy')),
          onTap: () => openLink(context, Uri.parse(privacyUrl)),
        ),
        ListTile(
          leading: const Icon(Icons.logout, color: QosyuColors.wine),
          title: Text(s.t('profile.logout'), style: const TextStyle(color: QosyuColors.wine)),
          onTap: _logout,
        ),
      ]),
    );
  }
}
