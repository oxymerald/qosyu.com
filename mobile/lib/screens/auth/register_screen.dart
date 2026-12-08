import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../config.dart';
import '../../l10n/strings.dart';
import '../../state/session.dart';
import '../../theme.dart';
import '../../widgets/common.dart';

class RegisterScreen extends StatefulWidget {
  const RegisterScreen({super.key});

  @override
  State<RegisterScreen> createState() => _RegisterScreenState();
}

class _RegisterScreenState extends State<RegisterScreen> {
  final _form = GlobalKey<FormState>();
  final _company = TextEditingController();
  final _email = TextEditingController();
  final _password = TextEditingController();
  String _role = 'sme';
  bool _consent = false;
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _company.dispose();
    _email.dispose();
    _password.dispose();
    super.dispose();
  }

  /// The same rule as the server (app/auth.py): 8+ characters, a letter and a digit.
  String? _checkPassword(S s, String? value) {
    final text = value ?? '';
    if (text.length < 8 || !RegExp(r'[A-Za-zА-Яа-я]').hasMatch(text) ||
        !RegExp(r'\d').hasMatch(text)) {
      return s.t('validate.password');
    }
    return null;
  }

  Future<void> _submit() async {
    final s = S.of(context);
    if (!_form.currentState!.validate()) return;
    if (!_consent) {
      setState(() => _error = s.t('register.needConsent'));
      return;
    }
    final session = context.read<SessionStore>();
    final navigator = Navigator.of(context);
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await session.register(
        email: _email.text,
        password: _password.text,
        companyName: _company.text,
        role: _role,
      );
      // Logged in: the home screen is already underneath, close this one.
      navigator.popUntil((route) => route.isFirst);
    } catch (error) {
      if (mounted) setState(() => _error = errorMessage(s, error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = S.of(context);
    return Scaffold(
      appBar: AppBar(title: Text(s.t('register.title'))),
      body: SafeArea(
        child: Form(
          key: _form,
          child: ListView(padding: const EdgeInsets.all(20), children: [
            Text(s.t('register.role'), style: Theme.of(context).textTheme.titleSmall),
            const SizedBox(height: 8),
            SegmentedButton<String>(
              segments: [
                ButtonSegment(value: 'sme', icon: const Icon(Icons.storefront), label: Text(s.t('role.sme'))),
                ButtonSegment(value: 'recycler', icon: const Icon(Icons.local_shipping), label: Text(s.t('role.recycler'))),
              ],
              selected: {_role},
              onSelectionChanged: (selection) => setState(() => _role = selection.first),
            ),
            const SizedBox(height: 6),
            Text(s.t(_role == 'sme' ? 'register.smeHint' : 'register.recyclerHint'),
                style: const TextStyle(color: QosyuColors.muted, fontSize: 13)),
            const SizedBox(height: 16),
            TextFormField(
              controller: _company,
              textCapitalization: TextCapitalization.sentences,
              textInputAction: TextInputAction.next,
              decoration: InputDecoration(labelText: s.t('field.company')),
              validator: (value) => (value ?? '').trim().length < 2 ? s.t('validate.company') : null,
            ),
            const SizedBox(height: 12),
            TextFormField(
              controller: _email,
              keyboardType: TextInputType.emailAddress,
              autofillHints: const [AutofillHints.email],
              textInputAction: TextInputAction.next,
              decoration: InputDecoration(labelText: s.t('field.email')),
              validator: (value) => (value ?? '').contains('@') ? null : s.t('validate.email'),
            ),
            const SizedBox(height: 12),
            TextFormField(
              controller: _password,
              obscureText: true,
              autofillHints: const [AutofillHints.newPassword],
              decoration: InputDecoration(labelText: s.t('field.password'), helperText: s.t('validate.password')),
              validator: (value) => _checkPassword(s, value),
            ),
            const SizedBox(height: 8),
            CheckboxListTile(
              value: _consent,
              contentPadding: EdgeInsets.zero,
              controlAffinity: ListTileControlAffinity.leading,
              onChanged: (value) => setState(() => _consent = value ?? false),
              title: Text(s.t('register.consent')),
            ),
            Align(
              alignment: Alignment.centerLeft,
              child: TextButton(
                onPressed: () => openLink(context, Uri.parse(privacyUrl)),
                child: Text(s.t('profile.privacy')),
              ),
            ),
            if (_error != null) ...[
              const SizedBox(height: 8),
              Text(_error!, style: const TextStyle(color: QosyuColors.wine)),
            ],
            const SizedBox(height: 16),
            FilledButton(
              onPressed: _busy ? null : _submit,
              child: _busy
                  ? const SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2))
                  : Text(s.t('register.submit')),
            ),
          ]),
        ),
      ),
    );
  }
}
