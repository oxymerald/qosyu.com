import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:geolocator/geolocator.dart';
import 'package:latlong2/latlong.dart';
import 'package:provider/provider.dart';

import '../../l10n/strings.dart';
import '../../models/models.dart';
import '../../state/session.dart';
import '../../theme.dart';
import '../../widgets/common.dart';
import '../../widgets/qosyu_map.dart';

/// New pickup request: point on the map, waste type, weight, optional address and pickup window.
class CreateRequestScreen extends StatefulWidget {
  const CreateRequestScreen({super.key});

  @override
  State<CreateRequestScreen> createState() => _CreateRequestScreenState();
}

class _CreateRequestScreenState extends State<CreateRequestScreen> {
  final _form = GlobalKey<FormState>();
  final _map = MapController();
  final _weight = TextEditingController();
  final _address = TextEditingController();
  final _note = TextEditingController();
  LatLng? _point;
  String _type = 'cardboard';
  bool _useWindow = false;
  TimeOfDay _from = const TimeOfDay(hour: 9, minute: 0);
  TimeOfDay _to = const TimeOfDay(hour: 18, minute: 0);
  bool _busy = false;
  bool _locating = false;

  // Server limits (app/schemas.py): window inside 08:00–20:00, at least an hour.
  static const _dayStart = 8 * 60;
  static const _dayEnd = 20 * 60;

  @override
  void dispose() {
    _weight.dispose();
    _address.dispose();
    _note.dispose();
    super.dispose();
  }

  int _minutes(TimeOfDay time) => time.hour * 60 + time.minute;
  String _clock(TimeOfDay time) => '${time.hour.toString().padLeft(2, '0')}:${time.minute.toString().padLeft(2, '0')}';

  bool get _windowValid =>
      _minutes(_from) >= _dayStart && _minutes(_to) <= _dayEnd && _minutes(_to) - _minutes(_from) >= 60;

  Future<void> _locate() async {
    final s = S.of(context);
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _locating = true);
    try {
      if (!await Geolocator.isLocationServiceEnabled()) {
        showMessage(messenger, s.t('location.off'), error: true);
        return;
      }
      var permission = await Geolocator.checkPermission();
      if (permission == LocationPermission.denied) permission = await Geolocator.requestPermission();
      if (permission == LocationPermission.denied || permission == LocationPermission.deniedForever) {
        showMessage(messenger, s.t('location.denied'), error: true);
        return;
      }
      final position = await Geolocator.getCurrentPosition(
        locationSettings: const LocationSettings(accuracy: LocationAccuracy.high, timeLimit: Duration(seconds: 20)),
      );
      if (!mounted) return;
      final point = LatLng(position.latitude, position.longitude);
      setState(() => _point = point);
      _map.move(point, 16);
    } catch (_) {
      showMessage(messenger, s.t('location.failed'), error: true);
    } finally {
      if (mounted) setState(() => _locating = false);
    }
  }

  Future<void> _pickTime({required bool start}) async {
    final picked = await showTimePicker(
      context: context,
      initialTime: start ? _from : _to,
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(alwaysUse24HourFormat: true),
        child: child!,
      ),
    );
    if (picked == null || !mounted) return;
    setState(() {
      if (start) {
        _from = picked;
      } else {
        _to = picked;
      }
    });
  }

  Future<void> _submit() async {
    final s = S.of(context);
    final messenger = ScaffoldMessenger.of(context);
    final navigator = Navigator.of(context);
    final api = context.read<SessionStore>().api;
    final point = _point;
    if (point == null) {
      showMessage(messenger, s.t('create.pickPoint'), error: true);
      return;
    }
    if (!_form.currentState!.validate()) return;
    if (_useWindow && !_windowValid) {
      showMessage(messenger, s.t('create.windowInvalid'), error: true);
      return;
    }
    setState(() => _busy = true);
    try {
      final created = await api.createRequest(
        wasteType: _type,
        weightKg: double.parse(_weight.text.trim().replaceAll(',', '.')),
        latitude: point.latitude,
        longitude: point.longitude,
        address: _address.text,
        pickupNote: _note.text,
        pickupFrom: _useWindow ? _clock(_from) : null,
        pickupTo: _useWindow ? _clock(_to) : null,
      );
      showMessage(messenger, s.t('create.done', {'id': created.id}));
      navigator.pop(true);
    } catch (error) {
      showMessage(messenger, errorMessage(s, error), error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = S.of(context);
    final point = _point;
    return Scaffold(
      appBar: AppBar(title: Text(s.t('create.title'))),
      body: Form(
        key: _form,
        child: ListView(children: [
          SizedBox(
            height: 300,
            child: Stack(children: [
              QosyuMap(
                controller: _map,
                center: point ?? const LatLng(47.1167, 51.8833),
                onTap: (tapped) => setState(() => _point = tapped),
                layers: [
                  if (point != null)
                    MarkerLayer(markers: [
                      Marker(
                        point: point,
                        width: 44,
                        height: 44,
                        alignment: Alignment.topCenter,
                        child: const Icon(Icons.location_on, color: QosyuColors.wine, size: 44),
                      ),
                    ]),
                ],
              ),
              Positioned(
                right: 12,
                bottom: 28,
                child: FloatingActionButton.small(
                  heroTag: 'locate',
                  onPressed: _locating ? null : _locate,
                  tooltip: s.t('create.myLocation'),
                  child: _locating
                      ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                      : const Icon(Icons.my_location),
                ),
              ),
            ]),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
            child: Text(
              point == null
                  ? s.t('create.tapMap')
                  : '${s.t('create.point')}: ${point.latitude.toStringAsFixed(5)}, ${point.longitude.toStringAsFixed(5)}',
              style: const TextStyle(color: QosyuColors.muted, fontSize: 13),
            ),
          ),
          Padding(
            padding: const EdgeInsets.all(16),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Text(s.t('create.type'), style: Theme.of(context).textTheme.titleSmall),
              const SizedBox(height: 8),
              Wrap(spacing: 8, runSpacing: 8, children: [
                for (final type in wasteTypes)
                  ChoiceChip(
                    avatar: Icon(wasteIcon(type), size: 18),
                    label: Text(s.t('waste.$type')),
                    selected: _type == type,
                    onSelected: (_) => setState(() => _type = type),
                  ),
              ]),
              const SizedBox(height: 16),
              TextFormField(
                controller: _weight,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: InputDecoration(labelText: s.t('create.weight'), suffixText: s.t('unit.kg')),
                validator: (value) {
                  final kg = double.tryParse((value ?? '').trim().replaceAll(',', '.'));
                  return kg == null || kg <= 0 || kg > 50000 ? s.t('validate.weight') : null;
                },
              ),
              const SizedBox(height: 12),
              TextFormField(
                controller: _address,
                maxLength: 300,
                decoration: InputDecoration(labelText: s.t('create.address'), hintText: s.t('create.addressHint')),
              ),
              TextFormField(
                controller: _note,
                maxLength: 500,
                maxLines: 2,
                decoration: InputDecoration(labelText: s.t('create.note'), hintText: s.t('create.noteHint')),
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                value: _useWindow,
                onChanged: (value) => setState(() => _useWindow = value),
                title: Text(s.t('create.window')),
                subtitle: Text(s.t('create.windowHint')),
              ),
              if (_useWindow)
                Row(children: [
                  Expanded(
                    child: OutlinedButton(
                      onPressed: () => _pickTime(start: true),
                      child: Text('${s.t('create.from')} ${_clock(_from)}'),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: OutlinedButton(
                      onPressed: () => _pickTime(start: false),
                      child: Text('${s.t('create.to')} ${_clock(_to)}'),
                    ),
                  ),
                ]),
              if (_useWindow && !_windowValid)
                Padding(
                  padding: const EdgeInsets.only(top: 8),
                  child: Text(s.t('create.windowInvalid'), style: const TextStyle(color: QosyuColors.wine)),
                ),
              const SizedBox(height: 20),
              FilledButton(
                onPressed: _busy ? null : _submit,
                child: _busy
                    ? const SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2))
                    : Text(s.t('create.submit')),
              ),
              const SizedBox(height: 24),
            ]),
          ),
        ]),
      ),
    );
  }
}
