"""
One-off conversion of the two Davis WeatherLink exports into the app's files.

    python -I tools/build_history.py <export from 2011, compact> <export from 2014, tab>

- compact export (no header, UTC, wind in m/s): used for Aug 2011 - 2013
- tab export (Belgian local time, km/h, with min/max and solar): from 2014
"""
import os
import sys
from datetime import timezone

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'streamlit_app'))
import history  # noqa: E402

# The archive ends with 2025: January - May 2026 of the old station is left out.
ARCHIVE_END = pd.Timestamp('2026-01-01')
LIVE_START = pd.Timestamp('2026-06-01').date()  # first day of the LoRaWAN sensor

# Cleaning (local time). Sensors stopped late 2025 (only zeros after).
WIND_VALID_UNTIL = pd.Timestamp('2025-12-27 16:00')
RAIN_VALID_UNTIL = pd.Timestamp('2025-12-28 16:15')

COMPASS = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW']
DEGREES = {name: i * 22.5 for i, name in enumerate(COMPASS)}


def num(series):
    return pd.to_numeric(series, errors='coerce')


def frame(local, **columns):
    out = pd.DataFrame(columns)
    out['local'] = local
    return out


def read_tab_export(path):
    r = pd.read_csv(path, sep='\t', skiprows=2, header=None, dtype=str, encoding='latin-1')
    r = r.apply(lambda s: s.str.strip())
    return frame(
        pd.to_datetime(r[0] + ' ' + r[1], format='%d/%m/%y %H:%M'),
        sht_temperature_avg=num(r[2]), sht_temperature_max=num(r[3]), sht_temperature_min=num(r[4]),
        sht_humidity_avg=num(r[5]), wind_speed_kmh_avg=num(r[7]), wind_direction=r[8].map(DEGREES),
        wind_speed_kmh_max=num(r[10]), bmp_pressure_avg=num(r[16]) * 100, rain_mm=num(r[17]),
        light_intensity_avg=num(r[19]), light_intensity_max=num(r[21]), interval_min=num(r[34]),
    )


def read_compact_export(path, before):
    with open(path, encoding='latin-1') as f:
        rows = [line.split() for line in f if line.strip() and not line.startswith('//')]
    r = pd.DataFrame(rows)
    utc = pd.to_datetime(r[1], format='%Y%m%d%H%M').dt.tz_localize('UTC')
    local = utc.dt.tz_convert(history.TZ).dt.tz_localize(None)
    out = frame(
        local,
        sht_temperature_avg=num(r[2]), sht_humidity_avg=num(r[3]),
        wind_speed_kmh_avg=(num(r[4]) * 3.6).round(1), wind_direction=r[5].map(DEGREES),
        wind_speed_kmh_max=(num(r[6]) * 3.6).round(1), rain_mm=num(r[9]),
        bmp_pressure_avg=(num(r[11]) * 100).round(),
    )
    out['interval_min'] = local.diff().dt.total_seconds().div(60).where(lambda m: (m > 0) & (m <= 30)).fillna(30)
    return out[out['local'] < before]


def main(compact_path, tab_path):
    tab = read_tab_export(tab_path)
    compact = read_compact_export(compact_path, before=tab['local'].min())
    d = pd.concat([compact, tab], ignore_index=True)
    for col in history.MEASUREMENT_COLUMNS:
        if col not in d.columns:
            d[col] = np.nan

    local = d['local']
    d.loc[local > WIND_VALID_UNTIL, ['wind_speed_kmh_avg', 'wind_speed_kmh_max', 'wind_direction']] = np.nan
    d.loc[local > RAIN_VALID_UNTIL, 'rain_mm'] = np.nan
    d.loc[d['light_intensity_avg'].isna(), 'light_intensity_max'] = np.nan
    for col in ('light_intensity_avg', 'light_intensity_max'):
        d.loc[d[col] < 1, col] = 0

    # Davis stamps the END of an interval: the 00:00 record belongs to the day before.
    midnight = local == local.dt.normalize()
    local = local - pd.to_timedelta(midnight.astype(int), unit='s')
    d['received_at'] = local.dt.tz_localize(
        history.TZ, ambiguous=np.ones(len(d), bool), nonexistent='shift_forward').dt.tz_convert('UTC')
    d = d[local < ARCHIVE_END]

    d = d[['received_at', *history.MEASUREMENT_COLUMNS, 'interval_min']]
    d = d.drop_duplicates().sort_values('received_at', kind='stable').reset_index(drop=True)
    # Clock changes give a few DIFFERENT records the same time: keep both, 1 s apart.
    d['received_at'] += pd.to_timedelta(d.groupby('received_at').cumcount(), unit='s')

    # Later rows already in the archive (tools/import_ecowitt.py) stay.
    old = history.read(history.FULL_PATH)
    if not old.empty:
        later = old[old['received_at'] >= ARCHIVE_END.tz_localize(history.TZ)]
        d['received_at'] = d['received_at'].dt.tz_convert(timezone.utc)
        d = pd.concat([d, later], ignore_index=True)

    # Sheet rows (utils copies them into the full archive) stay out of the files on GitHub.
    archive = d[d['received_at'] < pd.Timestamp(LIVE_START).tz_localize(history.TZ)]
    recent = archive[archive['received_at'] >= pd.Timestamp.now(tz='UTC') - pd.Timedelta(days=365)]
    history.write(d, history.FULL_PATH)
    history.write(recent, history.RECENT_PATH)
    # Old archive days are rebuilt from scratch; days cleaned out of the sheet stay.
    days = history.read(history.DAILY_PATH)
    if not days.empty:
        history.write(days[history.local_dates(days['received_at']) >= LIVE_START], history.DAILY_PATH)
    history.upsert_daily(history.daily_summary(archive))

    print(f'rows: {len(compact)} (2011-2013) + {len(tab)} (2014-) -> {len(d)} unique')
    print(f"range: {d['received_at'].min()} .. {d['received_at'].max()}")
    print(f'recent detail: {len(recent)} rows')
    for path in (history.FULL_PATH, history.RECENT_PATH, history.DAILY_PATH):
        print(f'{os.path.basename(path)}: {os.path.getsize(path) / 1e6:.2f} MB')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
