"""
Add Ecowitt exports (station ECO Affligem, 30 min) to the archive: January - May
2026, between the Davis archive and the LoRaWAN sensor. Safe to run again.

    python -I tools/import_ecowitt.py <folder with all_ECOAffligem*.xlsx>
"""
import glob
import os
import sys
from datetime import timezone

import numpy as np
import openpyxl
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'streamlit_app'))
import history  # noqa: E402

START = pd.Timestamp('2026-01-01')
END = pd.Timestamp('2026-06-01')  # LoRaWAN sensor takes over
MMHG_TO_PA = 133.322
PRESSURE_OFFSET_PA = 390  # Davis minus Ecowitt, median over Jan - May 2026


def read_export(path):
    ws = openpyxl.load_workbook(path, read_only=True, data_only=True).worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    # Two header rows: group, then name with unit. Other unit -> KeyError below.
    groups = pd.Series(rows[0]).ffill()
    names = [f'{g}/{n}' if n else g for g, n in zip(groups, rows[1])]
    return pd.DataFrame(rows[2:], columns=names)


def read_folder(folder):
    files = sorted(glob.glob(os.path.join(folder, 'all_ECOAffligem*.xlsx')))
    if not files:
        sys.exit(f'no all_ECOAffligem*.xlsx in {folder}')
    r = pd.concat([read_export(f) for f in files], ignore_index=True)
    r['Time'] = pd.to_datetime(r['Time'], format='%Y-%m-%d %H:%M')  # local, start of interval
    r = r.drop_duplicates('Time').sort_values('Time').reset_index(drop=True)

    def num(column):
        return pd.to_numeric(r[column], errors='coerce')

    # Rain per row = step of the month counter (day counter carries over midnight).
    total = num('Rainfall/Monthly(mm)')
    month = r['Time'].dt.to_period('M')
    step = total.diff()
    rain = step.where((month == month.shift()) & (step >= 0), total).round(1)

    d = pd.DataFrame({
        'sht_temperature_avg': num('Outdoor/Temperature(℃)'),
        'sht_temperature_max': num('Outdoor/Temperature High(℃)'),
        'sht_temperature_min': num('Outdoor/Temperature Low(℃)'),
        'sht_humidity_avg': num('Outdoor/Humidity(%)'),
        'bmp_pressure_avg': (num('Pressure/Relative(mmHg)') * MMHG_TO_PA + PRESSURE_OFFSET_PA).round(),
        'wind_speed_kmh_avg': num('Wind/Wind Speed(km/h)'),
        'wind_speed_kmh_max': num('Wind/Wind Gust(km/h)'),
        'wind_direction': (num('Wind/Wind Direction(º)') % 360).where(num('Wind/Wind Gust(km/h)') > 0),
        'rain_mm': rain,
        'light_intensity_avg': num('Solar and UVI/Solar(W/m²)'),
        'light_intensity_max': np.nan,  # not in the export
        'interval_min': 30.0,
    })
    inside = (r['Time'] >= START) & (r['Time'] < END)
    d, times = d[inside].copy(), r.loc[inside, 'Time']
    d.insert(0, 'received_at', times.dt.tz_localize(history.TZ).dt.tz_convert(timezone.utc))
    return d[['received_at', *history.MEASUREMENT_COLUMNS, 'interval_min']].reset_index(drop=True)


def replace_period(path, new):
    """Swap the START - END rows of a detail file for `new`."""
    old = history.read(path)
    local = old['received_at'].dt.tz_convert(history.TZ).dt.tz_localize(None)
    both = pd.concat([old[(local < START) | (local >= END)], new], ignore_index=True)
    history.write(both.sort_values('received_at', kind='stable').reset_index(drop=True), path)


def main(folder):
    if not history.has_full_history():
        sys.exit(f'full archive not found: {history.FULL_PATH}')
    d = read_folder(folder)
    replace_period(history.FULL_PATH, d)
    replace_period(history.RECENT_PATH, d[d['received_at'] >= pd.Timestamp.now(tz='UTC') - pd.Timedelta(days=365)])
    history.upsert_daily(history.daily_summary(d))

    local = d['received_at'].dt.tz_convert(history.TZ)
    print(f'{len(d)} rows, {local.min()} .. {local.max()}')
    print('rain per month:', d.groupby(local.dt.month)['rain_mm'].sum().round(1).to_dict())


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
