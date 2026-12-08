# QOSYU — мобильное приложение (Flutter)

Нативное приложение для бизнеса, переработчиков и администратора. Говорит с тем же
API, что и сайт. План работ — [PLAN.md](PLAN.md).

## Как устроено

```
lib/
  main.dart              запуск: восстановить сессию → показать нужный экран
  app.dart               MaterialApp: тема, язык, какой экран открыть
  config.dart            адрес сервера и ссылки
  theme.dart             цвета и стиль
  api/api_client.dart    HTTP + JSON + токен + ошибки (ApiException)
  api/qosyu_api.dart     все запросы к серверу — одно место на каждый эндпоинт
  models/models.dart     данные сервера: пользователь, заявка, зона, маршрут…
  state/session.dart     вход / выход / язык, хранение токена
  l10n/strings.dart      все тексты на русском, казахском, английском
  widgets/               общие куски: загрузка с ошибкой и «повторить», карта, статусы
  screens/auth/          вход, регистрация
  screens/sme/           заявки бизнеса, новая заявка, ESG
  screens/recycler/      зоны, маршрут, завершение рейса, история
  screens/admin/         пользователи, метрики пилота
  screens/home_shell.dart  нижнее меню — своё у каждой роли
  screens/profile_screen.dart
test/                    тесты (запускаются в CI)
tool/                    генерация иконок и настройка Android-части
```

## Частые изменения

| Что | Где |
|---|---|
| Текст на экране | `lib/l10n/strings.dart` — ключ во всех трёх языках (тест проверит) |
| Новый запрос к серверу | метод в `lib/api/qosyu_api.dart`, модель в `lib/models/models.dart` |
| Новый экран для роли | `lib/screens/...` и вкладка в `lib/screens/home_shell.dart` |
| Цвета | `lib/theme.dart` |
| Адрес сервера | `lib/config.dart` или `--dart-define=API_BASE=...` |
| Иконка | заменить `app/static/brand/qosyu-symbol.png` → `python3 mobile/tool/make_icons.py` → `dart run flutter_launcher_icons` |
| Версия | ставится в CI из номера сборки (`--build-number`) |

## Сборка

Всё собирается в GitHub Actions (`.github/workflows/mobile.yml`) при каждом изменении `mobile/`:
анализ кода, тесты, APK. На `main` подписанный APK публикуется как релиз:
**https://github.com/oxymerald/qosyu.com/releases/latest/download/qosyu.apk**

Локально (по желанию): установить Flutter, затем

```bash
cd mobile
flutter pub get
flutter run                                     # телефон по USB или эмулятор
flutter run --dart-define=API_BASE=http://10.0.2.2:8000   # с локальным сервером из эмулятора
flutter test
```

Подписанная сборка локально: `QOSYU_KEYSTORE_FILE=/путь/qosyu-release.p12 QOSYU_KEYSTORE_PASSWORD=... flutter build apk --release`.

## Ключ подписи

Только у владельца (папка `android-signing`) и в секретах GitHub `ANDROID_KEYSTORE_BASE64`,
`ANDROID_KEYSTORE_PASSWORD`. Без ключа CI собирает APK с отладочной подписью — его можно
поставить для проверки, но обновить поверх подписанной версии нельзя.
