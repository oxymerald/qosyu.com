import 'package:flutter/material.dart';

/// Brand colours, the same as on the site (app/static/css/app.css).
class QosyuColors {
  static const wine = Color(0xFF990011);
  static const wineDark = Color(0xFF6E000C);
  static const blush = Color(0xFFF8F1F3);
  static const muted = Color(0xFF6B6F7B);
  static const ok = Color(0xFF1E7A46);
  static const warn = Color(0xFFB26A00);
}

ThemeData buildTheme() {
  final scheme = ColorScheme.fromSeed(seedColor: QosyuColors.wine, primary: QosyuColors.wine);
  return ThemeData(
    useMaterial3: true,
    colorScheme: scheme,
    scaffoldBackgroundColor: Colors.white,
    appBarTheme: const AppBarTheme(
      backgroundColor: Colors.white,
      foregroundColor: Color(0xFF282B34),
      surfaceTintColor: Colors.transparent,
      centerTitle: false,
    ),
    inputDecorationTheme: const InputDecorationTheme(border: OutlineInputBorder()),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(minimumSize: const Size(64, 48)),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(minimumSize: const Size(64, 48)),
    ),
    cardTheme: const CardThemeData(
      color: QosyuColors.blush,
      elevation: 0,
      margin: EdgeInsets.symmetric(horizontal: 16, vertical: 6),
    ),
  );
}
