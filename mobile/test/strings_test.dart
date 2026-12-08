import 'package:flutter_test/flutter_test.dart';
import 'package:qosyu/l10n/strings.dart';

void main() {
  test('every language has every key with the same placeholders', () {
    final reference = appStrings['ru']!;
    final placeholder = RegExp(r'\{(\w+)\}');
    Set<String> names(String text) => placeholder.allMatches(text).map((m) => m.group(1)!).toSet();
    for (final lang in S.languages) {
      final texts = appStrings[lang]!;
      expect(texts.keys.toSet(), reference.keys.toSet(), reason: lang);
      for (final key in reference.keys) {
        expect(names(texts[key]!), names(reference[key]!), reason: '$lang $key');
      }
    }
  });

  test('placeholders are filled and unknown keys fall back', () {
    expect(const S('en').t('zone.title', {'id': 7}), 'Zone #7');
    expect(const S('kk').t('zone.title', {'id': 7}), '#7 аймақ');
    expect(const S('de').t('tab.zones'), 'Зоны');
    expect(const S('ru').t('no.such.key'), 'no.such.key');
  });
}
