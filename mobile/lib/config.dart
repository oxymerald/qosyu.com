/// Where the app talks to. For a local server run
/// `flutter run --dart-define=API_BASE=http://10.0.2.2:8000` (the emulator's host).
const String apiBase = String.fromEnvironment('API_BASE', defaultValue: 'https://qosyu.com');

const String privacyUrl = '$apiBase/privacy';
const String siteUrl = apiBase;

/// Atyrau city centre: maps open here until the user picks a point.
const double atyrauLat = 47.1167;
const double atyrauLon = 51.8833;

/// The Android package; OpenStreetMap asks apps to identify themselves.
const String appPackage = 'com.qosyu.app';
