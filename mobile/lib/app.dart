import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:provider/provider.dart';

import 'l10n/strings.dart';
import 'screens/auth/login_screen.dart';
import 'screens/home_shell.dart';
import 'state/session.dart';
import 'theme.dart';
import 'widgets/common.dart';

final navigatorKey = GlobalKey<NavigatorState>();

class QosyuApp extends StatelessWidget {
  const QosyuApp({super.key, required this.session});

  final SessionStore session;

  @override
  Widget build(BuildContext context) {
    // After logout or an expired session, close screens opened over the home screen.
    session.onSignedOut = () => navigatorKey.currentState?.popUntil((route) => route.isFirst);
    return ChangeNotifierProvider.value(
      value: session,
      child: Consumer<SessionStore>(
        builder: (context, s, _) => MaterialApp(
          title: 'QOSYU',
          navigatorKey: navigatorKey,
          debugShowCheckedModeBanner: false,
          theme: buildTheme(),
          locale: s.locale,
          supportedLocales: [for (final lang in S.languages) Locale(lang)],
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          home: s.restoring
              ? const _Splash()
              : s.restoreError != null
                  ? _RestoreFailed(error: s.restoreError!)
                  : s.loggedIn
                      ? const HomeShell()
                      : const LoginScreen(),
        ),
      ),
    );
  }
}

class _Splash extends StatelessWidget {
  const _Splash();

  @override
  Widget build(BuildContext context) => Scaffold(
        body: Center(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Image.asset('assets/brand/logo.png', width: 96, height: 96),
            const SizedBox(height: 24),
            const CircularProgressIndicator(),
            const SizedBox(height: 16),
            Text(S.of(context).t('common.connecting'), style: const TextStyle(color: QosyuColors.muted)),
          ]),
        ),
      );
}

class _RestoreFailed extends StatelessWidget {
  const _RestoreFailed({required this.error});

  final Object error;

  @override
  Widget build(BuildContext context) => Scaffold(
        body: SafeArea(
          child: ErrorPanel(error: error, onRetry: context.read<SessionStore>().restore),
        ),
      );
}
