import pandas as pd
import streamlit as st
import altair as alt
from astral import LocationInfo
from astral.sun import sun
from astral import moon as astral_moon
from datetime import date, timedelta
import numpy as np
# from streamlit_gsheets import GSheetsConnection
from datetime import datetime
import os
import pytz
import calendar
import uuid
import json
import time
import threading
import subprocess
import sys
import history
from urllib.request import urlopen
from pandas.tseries.frequencies import to_offset

CUSTOM_RANGE_LABEL = "Custom Range"
SPECIFIC_MONTH_LABEL = "Specific Month"
SPECIFIC_DAY_LABEL = "Specific Day"
SPECIFIC_YEAR_LABEL = "Specific Year"
TIME_OPTIONS = [
    "Last Hour",
    "Last 24 Hours",
    "Last 7 Days",
    "Since Midnight",
    "This Week",
    "This Month",
    SPECIFIC_DAY_LABEL,
    SPECIFIC_MONTH_LABEL,
    SPECIFIC_YEAR_LABEL,
    CUSTOM_RANGE_LABEL,
]
DEFAULT_TIME_RANGE = "Since Midnight"
TIME_RANGE_STATE_KEY = "selected_time_range"

# Views short enough that the axis date is just clutter (single day, or a
# rolling 24h window rarely worth calling out a day change for).
NO_DATE_AXIS_LABELS = {"Since Midnight", "Last 24 Hours"}


def axis_date_format(window_label):
    return '%H:%M' if window_label in NO_DATE_AXIS_LABELS else '%d %b %H:%M'

# Shared (cross-page) storage for the custom range picker: Europe/Brussels-local,
# tz-aware datetimes. CUSTOM_RANGE_VALID_KEY records whether From < To.
CUSTOM_RANGE_FROM_KEY = "custom_range_from_dt"
CUSTOM_RANGE_TO_KEY = "custom_range_to_dt"
CUSTOM_RANGE_VALID_KEY = "custom_range_valid"

# Shared (cross-page) storage for the Specific Month picker.
SPECIFIC_MONTH_YEAR_KEY = "specific_month_year"
SPECIFIC_MONTH_MONTH_KEY = "specific_month_month"

# Shared (cross-page) storage for the Specific Day picker.
SPECIFIC_DAY_KEY = "specific_day_date"

# Shared (cross-page) storage for the Specific Year picker.
SPECIFIC_YEAR_KEY = "specific_year"


def _sticky_widget(widget, label, store_key, **kwargs):
    """
    Widget whose pick lives in st.session_state[store_key], shared across pages.
    Never pass index/value: a default that follows the pick gives the widget a
    new identity on the next run, which drops the pick (had to select twice).
    Caller sets store_key before the first call.
    """
    widget_key = f"_widget_{store_key}"
    st.session_state[widget_key] = st.session_state[store_key]

    def save():
        st.session_state[store_key] = st.session_state[widget_key]

    return widget(label, key=widget_key, on_change=save, **kwargs)


def get_shared_time_range_selection(label="Select Time Range:", df=None):
    if st.session_state.get(TIME_RANGE_STATE_KEY) not in TIME_OPTIONS:
        st.session_state[TIME_RANGE_STATE_KEY] = DEFAULT_TIME_RANGE

    selected = _sticky_widget(st.selectbox, label, TIME_RANGE_STATE_KEY, options=TIME_OPTIONS)

    if selected == CUSTOM_RANGE_LABEL:
        _render_custom_range_pickers()
    elif selected == SPECIFIC_MONTH_LABEL:
        _render_specific_month_pickers(df)
    elif selected == SPECIFIC_DAY_LABEL:
        _render_specific_day_picker()
    elif selected == SPECIFIC_YEAR_LABEL:
        _render_specific_year_picker(df)

    return selected


def _render_specific_day_picker():
    """Renders the date picker for Specific Day and stores the selection in
    session state, shared across pages like the label itself."""
    tz = pytz.timezone('Europe/Brussels')
    today_local = datetime.now(tz).date()

    st.session_state.setdefault(SPECIFIC_DAY_KEY, today_local)
    _sticky_widget(st.date_input, "Day", SPECIFIC_DAY_KEY, max_value=today_local,
                   min_value=first_history_date())


def _render_specific_year_picker(df):
    """Year picker for Specific Year, shared across pages like the label itself."""
    now_year = datetime.now(pytz.timezone('Europe/Brussels')).year
    years = available_years(df) if df is not None and not df.empty else []
    years = years or [now_year]
    if st.session_state.get(SPECIFIC_YEAR_KEY, now_year) not in years:
        st.session_state[SPECIFIC_YEAR_KEY] = years[-1]
    st.session_state.setdefault(SPECIFIC_YEAR_KEY, now_year)
    _sticky_widget(st.selectbox, "Year", SPECIFIC_YEAR_KEY, options=years)


def _render_specific_month_pickers(df):
    """Renders the Year/Month pickers for Specific Month and stores the
    selection in session state, shared across pages like the label itself."""
    tz = pytz.timezone('Europe/Brussels')
    now_local = datetime.now(tz)

    years = None
    if df is not None and not df.empty and 'received_at' in df.columns:
        years = available_years(df)
    if not years:
        years = [now_local.year]

    if st.session_state.get(SPECIFIC_MONTH_YEAR_KEY, now_local.year) not in years:
        st.session_state[SPECIFIC_MONTH_YEAR_KEY] = years[-1]
    st.session_state.setdefault(SPECIFIC_MONTH_YEAR_KEY, now_local.year)
    st.session_state.setdefault(SPECIFIC_MONTH_MONTH_KEY, now_local.month)

    year_col, month_col = st.columns(2)
    with year_col:
        _sticky_widget(st.selectbox, "Year", SPECIFIC_MONTH_YEAR_KEY, options=years)
    with month_col:
        _sticky_widget(st.selectbox, "Month", SPECIFIC_MONTH_MONTH_KEY, options=list(range(1, 13)),
                       format_func=lambda m: calendar.month_name[m])


def _render_custom_range_pickers():
    """Renders the From/To date+time pickers for Custom Range and stores the
    resulting Europe/Brussels-local datetimes in session state, shared across
    pages the same way the selected label itself is shared."""
    tz = pytz.timezone('Europe/Brussels')
    now_local = datetime.now(tz)
    today_local = now_local.date()

    if CUSTOM_RANGE_FROM_KEY not in st.session_state:
        st.session_state[CUSTOM_RANGE_FROM_KEY] = now_local - timedelta(hours=24)
    if CUSTOM_RANGE_TO_KEY not in st.session_state:
        st.session_state[CUSTOM_RANGE_TO_KEY] = now_local

    # One stored value per picker, see _sticky_widget
    for side, key in (("from", CUSTOM_RANGE_FROM_KEY), ("to", CUSTOM_RANGE_TO_KEY)):
        st.session_state.setdefault(f"custom_{side}_date", st.session_state[key].date())
        st.session_state.setdefault(f"custom_{side}_time",
                                    st.session_state[key].time().replace(second=0, microsecond=0))

    from_col, to_col = st.columns(2)
    with from_col:
        from_date = _sticky_widget(st.date_input, "From date", "custom_from_date",
                                   max_value=today_local, min_value=first_history_date())
        from_time = _sticky_widget(st.time_input, "From time", "custom_from_time")
    with to_col:
        to_date = _sticky_widget(st.date_input, "To date", "custom_to_date",
                                 max_value=today_local, min_value=first_history_date())
        to_time = _sticky_widget(st.time_input, "To time", "custom_to_time")

    from_dt_local = tz.localize(datetime.combine(from_date, from_time))
    to_dt_local = tz.localize(datetime.combine(to_date, to_time))

    st.session_state[CUSTOM_RANGE_FROM_KEY] = from_dt_local
    st.session_state[CUSTOM_RANGE_TO_KEY] = to_dt_local

    if from_dt_local >= to_dt_local:
        st.session_state[CUSTOM_RANGE_VALID_KEY] = False
        st.warning("'From' must be before 'To'.")
        st.stop()

    st.session_state[CUSTOM_RANGE_VALID_KEY] = True

def get_google_sheet_df(sheet_id = "1yW0NiWeuWjEp08eymjFQ62CqKhSegNa_FXcgl68Kf4Q", sheet_gid=None, base_url="https://docs.google.com/spreadsheets/d/"):
    # Construct the base export URL
    url = f"{base_url}{sheet_id}/export?format=csv"
    
    # Append the specific gid if provided
    if sheet_gid:
        url += f"&gid={sheet_gid}"
    print(url)
    df = pd.read_csv(url)
    return df

def get_full_payload_colname(col_name):
    return f"uplink_message_decoded_payload_{col_name}"

# def get_metadata_google_sheet_col_name(col_name):
#     return f"uplink_message_decoded_payload{col_name}"
# --- Old data (see history.py): loaded only when a page asks for an old period ---
def _history_stamp():
    """Changes when a data file changes, so the caches below reload."""
    paths = (history.FULL_PATH, history.RECENT_PATH, history.DAILY_PATH, history.BACKUP_PATH)
    return tuple(os.path.getmtime(p) if os.path.exists(p) else 0 for p in paths)


@st.cache_resource(max_entries=2, show_spinner="Archief laden...")
def _daily_history(stamp):
    return history.read(history.DAILY_PATH)


def _pruned_rows(first_live):
    """Sheet rows that were removed from the sheet, from the local backup."""
    backup = history.read(history.BACKUP_PATH)
    if backup.empty:
        return backup
    old = backup[history.parse_times(backup['received_at']) < first_live]
    if old.empty:
        return old
    return _tidy_backup(old)


def _tidy_backup(rows):
    """Backup rows the way the app shows them (calibrated)."""
    curve = pd.read_csv(os.path.join(os.path.dirname(__file__), 'assets', 'LiPo_smooth_discharge_curve.csv'))
    rows = tidy_google_sheet_df(rows, curve)
    rows['interval_min'] = 5
    return rows


@st.cache_resource(max_entries=2, show_spinner="Archief laden...")
def _history_rows(stamp, first_live):
    """
    Everything older than the sheet, sorted by time. Full detail when the local
    archive is there; otherwise the last 365 days in detail and one row per day
    before that.
    """
    full = history.has_full_history()
    detail = history.read(history.FULL_PATH if full else history.RECENT_PATH)
    if full:
        pruned = _pruned_rows(first_live)
        if not pruned.empty:
            # The archive holds these sheet rows too (sync_full_history): take them once.
            detail = detail[detail['received_at'] < pruned['received_at'].min()]
            detail = pd.concat([detail, pruned], ignore_index=True)
    daily = _daily_history(stamp)
    if not detail.empty:
        detail = detail[detail['received_at'] < first_live]
    if not daily.empty:
        daily = daily[history.local_dates(daily['received_at']) < first_live.tz_convert(history.TZ).date()]
        if not detail.empty:
            daily = daily[~history.local_dates(daily['received_at']).isin(set(history.local_dates(detail['received_at'])))]
    parts = [p for p in (detail, daily) if not p.empty]
    if not parts:
        return pd.DataFrame({'received_at': pd.to_datetime([], utc=True)})
    return pd.concat(parts, ignore_index=True).sort_values('received_at', kind='stable').reset_index(drop=True)


def _first_live(live):
    first = live['received_at'].min() if not live.empty else pd.NaT
    return first if pd.notna(first) else pd.Timestamp.now(tz='UTC')


def first_history_date():
    """Start of the oldest month with data (for the date pickers), or None."""
    daily = _daily_history(_history_stamp())
    return history.local_dates(daily['received_at']).min().replace(day=1) if not daily.empty else None


def daily_history_before(live):
    """Old daily rows older than the live data (for the per-month tables)."""
    daily = _daily_history(_history_stamp())
    if daily.empty:
        return daily
    first_day = _first_live(live).tz_convert(history.TZ).date()
    return daily[history.local_dates(daily['received_at']) < first_day]


def available_years(live, col=None):
    """Years with live or old data (optionally: with values in `col`)."""
    years = set()
    for frame in (live, daily_history_before(live)):
        if frame.empty or (col is not None and col not in frame.columns):
            continue
        times = frame['received_at'] if col is None else frame.loc[frame[col].notna(), 'received_at']
        years.update(times.dt.tz_convert(history.TZ).dt.year.unique().tolist())
    return sorted(int(y) for y in years)


def with_history(live, start, end):
    """Old + live rows with start <= received_at <= end. Live columns are always present."""
    start, end = pd.Timestamp(start).tz_convert('UTC'), pd.Timestamp(end).tz_convert('UTC')
    live_part = live[(live['received_at'] >= start) & (live['received_at'] <= end)]
    first_live = _first_live(live)
    if start >= first_live:
        return live_part.copy()
    old = _history_rows(_history_stamp(), first_live)
    times = old['received_at']
    old = old.iloc[times.searchsorted(start, 'left'):times.searchsorted(end, 'right')]
    if old.empty:
        return live_part.copy()
    old = old.copy()
    old['seconds_since_now'] = (pd.Timestamp.now(tz='UTC') - old['received_at']).dt.total_seconds()
    parts = [old] + ([live_part] if not live_part.empty else [])
    out = pd.concat(parts, ignore_index=True)
    return out.reindex(columns=out.columns.union(live.columns, sort=False))


def with_history_month(live, year, month):
    tz = pytz.timezone('Europe/Brussels')
    start = tz.localize(datetime(year, month, 1))
    end = tz.localize(datetime(year + month // 12, month % 12 + 1, 1)) - timedelta(seconds=1)
    return with_history(live, start, end)


def _selected_bounds(window_label):
    """(start, end) of a picked period, or None for the windows relative to now."""
    tz = pytz.timezone('Europe/Brussels')
    now = datetime.now(tz)
    if window_label == CUSTOM_RANGE_LABEL and st.session_state.get(CUSTOM_RANGE_VALID_KEY, False):
        return st.session_state[CUSTOM_RANGE_FROM_KEY], st.session_state[CUSTOM_RANGE_TO_KEY]
    if window_label == SPECIFIC_MONTH_LABEL:
        year = st.session_state.get(SPECIFIC_MONTH_YEAR_KEY, now.year)
        month = st.session_state.get(SPECIFIC_MONTH_MONTH_KEY, now.month)
        return (tz.localize(datetime(year, month, 1)),
                tz.localize(datetime(year + month // 12, month % 12 + 1, 1)))
    if window_label == SPECIFIC_DAY_LABEL:
        day = st.session_state.get(SPECIFIC_DAY_KEY, now.date())
        start = tz.localize(datetime(day.year, day.month, day.day))
        return start, start + timedelta(days=1)
    if window_label == SPECIFIC_YEAR_LABEL:
        year = st.session_state.get(SPECIFIC_YEAR_KEY, now.year)
        return tz.localize(datetime(year, 1, 1)), tz.localize(datetime(year + 1, 1, 1))
    return None


def data_for_selection(live, window_label):
    """
    The data the selected period needs: `live` itself, or old + live rows when a
    picked period reaches back before the sheet. Includes a week before the
    start so the first wind bucket is complete.
    """
    bounds = _selected_bounds(window_label)
    if bounds is None or pd.Timestamp(bounds[0]).tz_convert('UTC') >= _first_live(live):
        return live
    return with_history(live, pd.Timestamp(bounds[0]) - timedelta(days=7), bounds[1])


def show_daily_only_note(df):
    if 'is_daily' in df.columns and df['is_daily'].eq(True).any():
        st.caption("Voor (een deel van) deze periode zijn online enkel dagwaarden beschikbaar. "
                   "De detaildata staat op de PC.")


def filter_by_recency(df, window_label=None, hours=0, minutes=0, seconds=0, 
                      time_colname = 'seconds_since_now', 
                      colname_unit = 'seconds', mode = 'live'):
    """
    Filters the dataframe to only include rows from 'now' back to a specific duration.
    Also supports semantic window labels (Since Midnight, This Week, This Month, This Year).
    """
    if df.empty:
        return df

    tz = pytz.timezone('Europe/Brussels')
    now = datetime.now(tz)

    # 0. Custom Range: filter directly on absolute received_at bounds,
    # bypassing the seconds_since_now / mode logic entirely.
    if window_label == CUSTOM_RANGE_LABEL:
        if not st.session_state.get(CUSTOM_RANGE_VALID_KEY, False):
            return df.iloc[0:0]
        start_utc = pd.Timestamp(st.session_state[CUSTOM_RANGE_FROM_KEY]).tz_convert('UTC')
        end_utc = pd.Timestamp(st.session_state[CUSTOM_RANGE_TO_KEY]).tz_convert('UTC')
        mask = (df['received_at'] >= start_utc) & (df['received_at'] <= end_utc)
        return df.loc[mask].copy()

    # 0b. Specific Month: filter to the calendar month chosen via the
    # Year/Month pickers, same absolute-bounds approach as Custom Range.
    if window_label == SPECIFIC_MONTH_LABEL:
        year = st.session_state.get(SPECIFIC_MONTH_YEAR_KEY, now.year)
        month = st.session_state.get(SPECIFIC_MONTH_MONTH_KEY, now.month)
        start_local = tz.localize(datetime(year, month, 1))
        if month == 12:
            end_local = tz.localize(datetime(year + 1, 1, 1))
        else:
            end_local = tz.localize(datetime(year, month + 1, 1))
        start_utc = start_local.astimezone(pytz.UTC)
        end_utc = end_local.astimezone(pytz.UTC)
        mask = (df['received_at'] >= start_utc) & (df['received_at'] < end_utc)
        return df.loc[mask].copy()

    # 0c. Specific Day: filter to the single calendar day chosen via the
    # date picker, same absolute-bounds approach as Custom Range.
    if window_label == SPECIFIC_DAY_LABEL:
        day = st.session_state.get(SPECIFIC_DAY_KEY, now.date())
        start_local = tz.localize(datetime(day.year, day.month, day.day))
        end_local = start_local + timedelta(days=1)
        start_utc = start_local.astimezone(pytz.UTC)
        end_utc = end_local.astimezone(pytz.UTC)
        mask = (df['received_at'] >= start_utc) & (df['received_at'] < end_utc)
        return df.loc[mask].copy()

    # 0d. Specific Year: the calendar year from the picker.
    if window_label == SPECIFIC_YEAR_LABEL:
        start, end = _selected_bounds(window_label)
        return df.loc[(df['received_at'] >= start) & (df['received_at'] < end)].copy()

    # 1. Handle semantic window labels
    if window_label:
        if window_label == "Last Hour":
            total_window_seconds = 3600
        elif window_label == "Last 24 Hours":
            total_window_seconds = 24 * 3600
        elif window_label == "Last 7 Days":
            total_window_seconds = 7 * 24 * 3600
        elif window_label == "Since Midnight":
            midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
            total_window_seconds = (now - midnight).total_seconds()
        elif window_label == "This Week":
            # Monday is 0, Sunday is 6
            days_since_monday = now.weekday()
            monday_midnight = (now - timedelta(days=days_since_monday)).replace(hour=0, minute=0, second=0, microsecond=0)
            total_window_seconds = (now - monday_midnight).total_seconds()
        elif window_label == "This Month":
            first_of_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            total_window_seconds = (now - first_of_month).total_seconds()
        elif window_label == "This Year":
            first_of_year = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
            total_window_seconds = (now - first_of_year).total_seconds()
        else:
            total_window_seconds = (hours * 3600) + (minutes * 60) + seconds
    else:
        # Default to provided hours/mins/secs
        total_window_seconds = (hours * 3600) + (minutes * 60) + seconds
    
    # 2. Filter the dataframe
    if mode == 'live':
        mask = df[time_colname] <= total_window_seconds
        filtered_df = df.loc[mask].copy()
        return filtered_df
    elif mode == 'last_session': 
        latest_recorded_second = df['seconds_since_now'].min()
        limit = latest_recorded_second + total_window_seconds
        mask = df[time_colname] <= limit
        filtered_df = df.loc[mask].copy()
        return filtered_df
    
    return df


def value_at_offset(frame, col, seconds_ago, time_colname='seconds_since_now'):
    """Finds the row whose recency is closest to `seconds_ago` and returns (value, received_at)."""
    valid = frame.dropna(subset=[col, time_colname])
    if valid.empty:
        return None, None
    idx = (valid[time_colname] - seconds_ago).abs().idxmin()
    return valid.loc[idx, col], valid.loc[idx, "received_at"]


def compute_heat_index_series(temp_c, rh_pct):
    """
    NWS heat index (Steadman 1979, Rothfusz 1990 regression, as revised/
    documented by NOAA in 1998): perceived temperature combining air
    temperature and relative humidity. Formula is defined in °F, so inputs
    are converted in and the result is converted back to °C.

    Below ~26.7°C (80°F) the NWS falls back to a simpler averaging formula
    (the full regression isn't valid/meaningful down there); above that,
    the full regression is used, with the official low-humidity (<13%)
    and high-humidity (>85%) correction terms applied where they apply.
    """
    temp_f = temp_c * 9 / 5 + 32
    rh = rh_pct

    simple_hi = 0.5 * (temp_f + 61.0 + ((temp_f - 68.0) * 1.2) + (rh * 0.094))
    use_full = ((simple_hi + temp_f) / 2) >= 80.0

    full_hi = (
        -42.379 + 2.04901523 * temp_f + 10.14333127 * rh - 0.22475541 * temp_f * rh
        - 0.00683783 * temp_f * temp_f - 0.05481717 * rh * rh
        + 0.00122874 * temp_f * temp_f * rh + 0.00085282 * temp_f * rh * rh
        - 0.00000199 * temp_f * temp_f * rh * rh
    )

    low_rh_mask = (rh < 13) & (temp_f >= 80) & (temp_f <= 112)
    low_rh_adj = ((13 - rh) / 4.0) * np.sqrt((17 - np.abs(temp_f - 95.0)) / 17.0)
    full_hi = np.where(low_rh_mask, full_hi - low_rh_adj, full_hi)

    high_rh_mask = (rh > 85) & (temp_f >= 80) & (temp_f <= 87)
    high_rh_adj = ((rh - 85) / 10.0) * ((87 - temp_f) / 5.0)
    full_hi = np.where(high_rh_mask, full_hi + high_rh_adj, full_hi)

    hi_f = np.where(use_full, full_hi, simple_hi)
    hi_c = (hi_f - 32) * 5 / 9
    return pd.Series(hi_c, index=temp_c.index) if hasattr(temp_c, 'index') else hi_c


def compute_dew_point_series(temp_c, rh_pct):
    """
    Dew point (°C) via the Magnus-Tetens approximation, using the commonly
    used b=17.62, c=243.12°C constants (accurate for -45..60°C, 1-100% RH).
    """
    b, c = 17.62, 243.12
    gamma = np.log(rh_pct / 100.0) + (b * temp_c) / (c + temp_c)
    dew_point_c = (c * gamma) / (b - gamma)
    return pd.Series(dew_point_c, index=temp_c.index) if hasattr(temp_c, 'index') else dew_point_c


def _minutes(df, default):
    """Minutes each record stands for (old data has other intervals than the sensor)."""
    return df['interval_min'].fillna(default) if 'interval_min' in df.columns else default


def _extreme(work, col, kind):
    """Values to take the max/min of: daily rows carry the day's own max/min."""
    name = f'{col}_day{kind}'
    return work[name].fillna(work[col]) if name in work.columns else work[col]


def compute_todays_solar_energy(df, col='light_intensity_avg', interval_minutes=5):
    """
    Rough estimate of today's solar irradiation energy per m², integrating the
    light sensor's average W/m² reading over its own nominal reporting interval.
    Each record only contributes for its own interval, so a reporting gap
    (LoRaWAN dropout, etc.) contributes nothing rather than assuming full power
    through the gap. Not a calibrated pyranometer reading - light_intensity is
    an empirically-scaled light sensor, so this is an estimate.
    Resets at local midnight. Returns (kwh_per_m2, mj_per_m2).
    """
    if df.empty or col not in df.columns:
        return 0.0, 0.0

    tz = pytz.timezone('Europe/Brussels')
    midnight_local = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    midnight_utc = midnight_local.astimezone(pytz.UTC)

    today = df[(df['received_at'] >= midnight_utc) & df[col].notna()]
    if today.empty:
        return 0.0, 0.0

    wh_per_m2 = (today[col] * (_minutes(today, interval_minutes) / 60)).sum()
    kwh_per_m2 = wh_per_m2 / 1000
    mj_per_m2 = wh_per_m2 * 3600 / 1_000_000
    return kwh_per_m2, mj_per_m2


def compute_daily_solar_energy(df, year, month, col='light_intensity_avg', interval_minutes=5):
    """
    Same estimate as compute_todays_solar_energy, broken down per calendar day
    (Europe/Brussels local) for the given year/month. Returns a DataFrame with
    one row per day of the month: date, day, kwh_per_m2, mj_per_m2, has_data
    (False if the sensor reported nothing that day), is_partial (True for
    today, if it falls within the requested month).
    """
    tz = pytz.timezone('Europe/Brussels')
    days_in_month = calendar.monthrange(year, month)[1]
    today_local_date = datetime.now(tz).date()
    month_start = pd.Timestamp(year, month, 1).date()
    month_end = pd.Timestamp(year, month, days_in_month).date()

    if not df.empty and col in df.columns:
        work = df.dropna(subset=['received_at', col]).copy()
        work['local_date'] = work['received_at'].dt.tz_convert(tz).dt.date
        work = work[(work['local_date'] >= month_start) & (work['local_date'] <= month_end)]
        wh_by_day = (work[col] * (_minutes(work, interval_minutes) / 60)).groupby(work['local_date']).sum()
    else:
        wh_by_day = pd.Series(dtype=float)

    rows = []
    for day in range(1, days_in_month + 1):
        date = pd.Timestamp(year, month, day).date()
        has_data = date in wh_by_day.index
        wh_per_m2 = float(wh_by_day.loc[date]) if has_data else 0.0
        rows.append({
            'date': date,
            'day': day,
            'kwh_per_m2': wh_per_m2 / 1000,
            'mj_per_m2': wh_per_m2 * 3600 / 1_000_000,
            'has_data': has_data,
            'is_partial': date == today_local_date,
        })
    return pd.DataFrame(rows)


def add_clearness_index(daily_df, latitude=50.924503, longitude=4.112950, energy_col='kwh_per_m2'):
    """
    Adds a 'kt_pct' column (helderheidsindex, 0-100%) to a daily solar-energy
    DataFrame as produced by compute_daily_solar_energy(): actual measured
    energy versus the theoretical top-of-atmosphere total for that day. For
    the partial "today" row, TOA is integrated only from local midnight to
    now so both sides of the ratio cover the same time window, rather than
    comparing a half-finished day against a full-day TOA total. Clamped to
    0-100% since the light sensor isn't a calibrated pyranometer and can
    occasionally read slightly above the theoretical maximum.
    """
    tz = pytz.timezone('Europe/Brussels')
    now_utc = datetime.now(pytz.UTC)

    def kt_for_row(row):
        if not row['has_data']:
            return float('nan')
        date_ = row['date']
        if row['is_partial']:
            midnight_utc = tz.localize(datetime.combine(date_, datetime.min.time())).astimezone(pytz.UTC)
            toa_wh = toa_energy_wh_per_m2(midnight_utc, now_utc, latitude, longitude)
        else:
            noon_utc = tz.localize(datetime.combine(date_, datetime.min.time().replace(hour=12))).astimezone(pytz.UTC)
            toa_wh = toa_daily_total_wh_per_m2(noon_utc, latitude)
        if toa_wh <= 0:
            return float('nan')
        actual_wh = row[energy_col] * 1000  # kWh/m² -> Wh/m²
        return max(0.0, min(100.0, actual_wh / toa_wh * 100))

    daily_df = daily_df.copy()
    daily_df['kt_pct'] = daily_df.apply(kt_for_row, axis=1)
    return daily_df


def compute_daily_rain(df, year, month, col='rain_mm'):
    """
    Total rainfall (mm) per calendar day (Europe/Brussels local) for the given
    live-sensor year/month. rain_mm is already a per-record amount, so daily
    total is a plain sum (no time-weighting, unlike the solar energy estimate).
    Returns a DataFrame with one row per day: date, day, rain_mm, has_data
    (False if the sensor reported nothing that day), is_partial (True for
    today, if it falls within the requested month).
    """
    tz = pytz.timezone('Europe/Brussels')
    days_in_month = calendar.monthrange(year, month)[1]
    today_local_date = datetime.now(tz).date()
    month_start = pd.Timestamp(year, month, 1).date()
    month_end = pd.Timestamp(year, month, days_in_month).date()

    if not df.empty and col in df.columns:
        work = df.dropna(subset=['received_at', col]).copy()
        work['local_date'] = work['received_at'].dt.tz_convert(tz).dt.date
        work = work[(work['local_date'] >= month_start) & (work['local_date'] <= month_end)]
        mm_by_day = work.groupby('local_date')[col].sum()
    else:
        mm_by_day = pd.Series(dtype=float)

    rows = []
    for day in range(1, days_in_month + 1):
        date = pd.Timestamp(year, month, day).date()
        has_data = date in mm_by_day.index
        rows.append({
            'date': date,
            'day': day,
            'rain_mm': float(mm_by_day.loc[date]) if has_data else 0.0,
            'has_data': has_data,
            'is_partial': date == today_local_date,
        })
    return pd.DataFrame(rows)


def compute_daily_temperature_stats(df, year, month, avg_col='sht_temperature_avg'):
    """
    Per calendar day (Europe/Brussels local) in the given year/month: the
    mean, max and min of the avg column (itself already a 5-min average,
    per record) across that day's records - i.e. the day's highest/lowest/
    mean 5-min-averaged reading, not a separate raw max/min column. Days
    with no data get NaN (there's no sensible zero-fallback for a
    temperature reading).
    Returns a DataFrame with one row per day: date, day, avg_avg, avg_max,
    avg_min, has_data, is_partial (True for today, if within the month).
    """
    tz = pytz.timezone('Europe/Brussels')
    days_in_month = calendar.monthrange(year, month)[1]
    today_local_date = datetime.now(tz).date()
    month_start = pd.Timestamp(year, month, 1).date()
    month_end = pd.Timestamp(year, month, days_in_month).date()

    if not df.empty and avg_col in df.columns:
        work = df.dropna(subset=['received_at']).copy()
        work['local_date'] = work['received_at'].dt.tz_convert(tz).dt.date
        work = work[(work['local_date'] >= month_start) & (work['local_date'] <= month_end)]
        work['_max'], work['_min'] = _extreme(work, avg_col, 'max'), _extreme(work, avg_col, 'min')
        daily_stats = work.groupby('local_date').agg(
            mean=(avg_col, 'mean'), max=('_max', 'max'), min=('_min', 'min'))
    else:
        daily_stats = pd.DataFrame(columns=['mean', 'max', 'min'])

    rows = []
    for day in range(1, days_in_month + 1):
        date = pd.Timestamp(year, month, day).date()
        has_data = date in daily_stats.index
        row_vals = daily_stats.loc[date] if has_data else None
        rows.append({
            'date': date,
            'day': day,
            'avg_avg': float(row_vals['mean']) if has_data and pd.notna(row_vals['mean']) else float('nan'),
            'avg_max': float(row_vals['max']) if has_data and pd.notna(row_vals['max']) else float('nan'),
            'avg_min': float(row_vals['min']) if has_data and pd.notna(row_vals['min']) else float('nan'),
            'has_data': has_data,
            'is_partial': date == today_local_date,
        })
    return pd.DataFrame(rows)


def compute_monthly_stats(df, year, month, col, mean_min_threshold=None):
    """compute_period_stats for one calendar month."""
    return compute_period_stats(df, date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1]),
                                col, mean_min_threshold)


def compute_period_stats(df, first_day, last_day, col, mean_min_threshold=None):
    """
    Mean, max and min of `col` (typically an *_avg column) across all
    records from first_day to last_day (Europe/Brussels local), plus the
    local date each of the max/min occurred on. Returns a dict with keys
    mean, max, max_date, min, min_date - all None if there's no data.

    mean_min_threshold: if given, the mean only considers rows where col >
    this value (e.g. light_intensity_avg > 1, to exclude nighttime zeros
    from dragging the average down) - max/min still use all rows.
    """
    tz = pytz.timezone('Europe/Brussels')

    empty_result = {'mean': None, 'max': None, 'max_date': None, 'min': None, 'min_date': None}
    if df.empty or col not in df.columns:
        return empty_result

    work = df.dropna(subset=['received_at', col]).copy()
    work['local_date'] = work['received_at'].dt.tz_convert(tz).dt.date
    work = work[(work['local_date'] >= first_day) & (work['local_date'] <= last_day)]
    if work.empty:
        return empty_result

    highs, lows = _extreme(work, col, 'max'), _extreme(work, col, 'min')
    max_idx = highs.idxmax()
    min_idx = lows.idxmin()
    values = work[col]
    if mean_min_threshold is not None:
        if f'{col}_daylight' in work.columns:
            values = work[f'{col}_daylight'].fillna(values)
        values = values[values > mean_min_threshold]
    # Daily and detail rows mixed: average per day first, so every day counts once.
    if 'is_daily' in work.columns and work['is_daily'].eq(True).any():
        values = values.groupby(work.loc[values.index, 'local_date']).mean()
    return {
        'mean': float(values.mean()) if not values.empty else None,
        'max': float(highs.loc[max_idx]),
        'max_date': work.loc[max_idx, 'local_date'],
        'min': float(lows.loc[min_idx]),
        'min_date': work.loc[min_idx, 'local_date'],
    }


def render_overview_table(data, first_day, last_day, rain_mm):
    """Gem/Max/Min per sensor over a period, as on Maandoverzicht and Jaaroverzicht."""
    pressure_df = data.copy()
    for col in pressure_df.columns:
        if col.startswith("bmp_pressure_avg"):
            pressure_df[col] = pressure_df[col] / 100

    dew_point_df = data.copy()
    if not dew_point_df.empty:
        dew_point_df["dew_point_avg"] = compute_dew_point_series(
            dew_point_df["sht_temperature_avg"], dew_point_df["sht_humidity_avg"]
        )

    # (label, source df, column, unit, show_gem, show_min, mean_min_threshold)
    rows_config = [
        ("Temperatuur", data, "sht_temperature_avg", "°C", True, True, None),
        ("Dauwpunt", dew_point_df, "dew_point_avg", "°C", True, True, None),
        ("Luchtvochtigheid", data, "sht_humidity_avg", "%", True, True, None),
        ("Luchtdruk", pressure_df, "bmp_pressure_avg", "hPa", True, True, None),
        ("Zon", data, "light_intensity_avg", "W/m²", True, False, 1),
        ("Wind", data, "wind_speed_kmh_avg", "km/h", True, False, None),
        ("Windstoot", data, "wind_speed_kmh_max", "km/h", False, False, None),
    ]

    table_rows = []
    for label, source_df, col, unit, show_gem, show_min, mean_min_threshold in rows_config:
        stats = compute_period_stats(source_df, first_day, last_day, col, mean_min_threshold=mean_min_threshold)
        max_str = f"{stats['max']:.1f} {unit} ({stats['max_date'].strftime('%d-%m')})" if stats['max'] is not None else "-"
        min_str = (
            f"{stats['min']:.1f} {unit} ({stats['min_date'].strftime('%d-%m')})"
            if show_min and stats['min'] is not None else "-"
        )
        table_rows.append({
            "Sensor": label,
            "Gem": f"{stats['mean']:.1f} {unit}" if show_gem and stats['mean'] is not None else "-",
            "Max": max_str,
            "Min": min_str,
        })

    table_rows.append({"Sensor": "Neerslag totaal", "Gem": f"{rain_mm:.1f} mm", "Max": "-", "Min": "-"})

    table_df = pd.DataFrame(table_rows).set_index("Sensor")
    table_df.index.name = None
    styled_table = table_df.style.set_table_styles([
        {'selector': 'th, td', 'props': [('border', '2px solid #d3d2ca')]},
        {'selector': 'th', 'props': [('background-color', '#ecebe3')]},
    ])
    st.table(styled_table)
    st.caption("Gem bij Zon telt enkel metingen > 1 W/m² mee, zodat de nacht (0 W/m²) het gemiddelde niet omlaag trekt.")


DUTCH_MONTHS = ['jan', 'feb', 'mrt', 'apr', 'mei', 'jun', 'jul', 'aug', 'sep', 'okt', 'nov', 'dec']


def render_daily_minmax_chart(days, year, column, unit, key, alt_text, zero=True, on=None):
    """
    Mean, max and min per day of `column` over one year, a checkbox per line.
    days: one row per day (daily summary columns). Missing days stay gaps.
    zero=False: y axis need not include 0 (pressure).
    on: lines ticked at first (all when None).
    """
    columns = {'Gemiddelde': column, 'Max': f'{column}_daymax', 'Min': f'{column}_daymin'}
    colors = {'Max': '#16A34A', 'Gemiddelde': '#2563EB', 'Min': '#DC2626'}

    with st.container(horizontal=True):
        shown = [name for name in columns if st.checkbox(name, value=on is None or name in on, key=f"{key}_{name}")]
    if not shown:
        st.info("Vink minstens één reeks aan.")
        return

    # Every calendar day between first and last: a missing day stays a gap in the line.
    # Noon without time zone, so the browser never shifts it to another day.
    days = days[days[column].notna()]
    local_day = days['received_at'].dt.tz_convert('Europe/Brussels').dt.tz_localize(None).dt.normalize()
    daily = days.set_index(local_day)[list(columns.values())].set_axis(list(columns), axis=1)
    daily = daily.reindex(pd.date_range(daily.index.min(), daily.index.max(), freq='D'))
    daily.index += pd.Timedelta(hours=12)
    daily = daily.rename_axis('dag').reset_index()
    # Line piece number: goes up at each missing day, so no line across a gap
    missing = daily[list(columns)].isna().all(axis=1)
    daily = daily.assign(stuk=missing.cumsum())[~missing]
    melted = daily.melt(id_vars=['dag', 'stuk'], value_vars=shown, var_name='Variable', value_name='Value')

    month_names = '[' + ','.join(f"'{m}'" for m in DUTCH_MONTHS) + ']'
    x = alt.X(
        'dag:T', title=None,
        scale=alt.Scale(domain=[alt.DateTime(year=year, month=1, date=1),
                                alt.DateTime(year=year, month=12, date=31, hours=23)]),
        axis=alt.Axis(tickCount='month', labelExpr=f"{month_names}[month(datum.value)]"),
    )
    base = alt.Chart(melted).encode(
        x=x,
        y=alt.Y('Value:Q', title=unit, scale=alt.Scale(zero=zero)),
        color=alt.Color('Variable:N', title=None, legend=alt.Legend(orient='bottom'),
                        scale=alt.Scale(domain=shown, range=[colors[name] for name in shown])),
    )

    near = alt.selection_point(on='mouseover', nearest=True, fields=['dag'], encodings=['x'], empty=False)
    selectors = alt.Chart(daily).mark_rule().encode(
        x=x,
        opacity=alt.value(0),
        tooltip=[alt.Tooltip('dag:T', title='Datum', format='%d/%m/%Y')]
                + [alt.Tooltip(f'{name}:Q', format='.1f') for name in shown],
    ).add_params(near)
    rules = alt.Chart(melted).mark_rule(color='#A1A6B4', strokeDash=[4, 4]).encode(x=x).transform_filter(near)
    points = base.mark_point(size=40, filled=True).encode(
        opacity=alt.condition(near, alt.value(1), alt.value(0))
    )

    chart = alt.layer(
        base.mark_line(strokeWidth=1.5).encode(detail='stuk:N'), selectors, rules, points
    ).properties(height=350)
    st.altair_chart(chart, width='stretch', alt=alt_text)
    st.caption("Per dag: het gemiddelde, de hoogste en de laagste meting.")


def filter_data(df, window_hours=1, mode='live'):
    if df.empty:
        return df
        
    if mode == 'live':
        # Your original logic: filter by actual recency
        total_seconds = window_hours * 3600
        return df[df['seconds_since_now'] <= total_seconds].copy()
        
    elif mode == 'last_session':
        # Show the most recent 'window' of data available, 
        # regardless of how long ago it happened.
        latest_recorded_second = df['seconds_since_now'].min() # assuming 0 is 'now'
        limit = latest_recorded_second + (window_hours * 3600)
        return df[df['seconds_since_now'] <= limit].copy()

# Raw columns whose stored unit differs from what someone reads off the
# dashboard and would naturally type as an Offset in the Kalibraties sheet
# (e.g. pressure is stored in Pa but shown/thought of in hPa). Multiplies
# the logged Offset before adding it to the raw column.
CALIBRATION_OFFSET_SCALE = {
    'bmp_pressure_avg': 100,
    'bmp_pressure_min': 100,
    'bmp_pressure_max': 100,
}


def apply_calibration_offsets(df):
    """
    Applies calibration corrections from the "Kalibraties" log (see
    get_calibration_log()) to df's sensor columns. For each row, the most
    recent calibration entry for that column (by Datum, Europe/Brussels
    local) whose date is on or before the row's received_at is used - each
    new calibration entry replaces the previous one for that column (not
    cumulative), since it reflects the sensor's calibration state at that
    point, not an incremental adjustment on top of the last one. Rows from
    before any calibration for a column are left untouched. Returns a copy;
    the input df is not mutated. A no-op (returns df as-is) if the log is
    empty or df has no received_at column.

    Each sensor column's log entries use either the "Offset" field
    (additive: df[col] + Offset) or the "Factor" field (multiplicative:
    df[col] * Factor), never both. A column whose log mixes the two is
    treated as a data-entry conflict: that column's calibration is skipped
    (raw values shown) and a warning is surfaced, rather than silently
    guessing which correction to apply.
    """
    if df.empty or 'received_at' not in df.columns:
        return df
    log = get_calibration_log()
    if log.empty:
        return df

    df = df.copy()
    tz = pytz.timezone('Europe/Brussels')
    local_date = df['received_at'].dt.tz_convert(tz).dt.normalize()
    has_factor_col = 'Factor' in log.columns

    for col in log['Kolom'].dropna().unique():
        if col not in df.columns:
            continue
        col_log = log[log['Kolom'] == col]
        offset_log = col_log[col_log['Datum'].notna() & col_log['Offset'].notna()].sort_values('Datum', kind='stable')
        factor_log = (
            col_log[col_log['Datum'].notna() & col_log['Factor'].notna()].sort_values('Datum', kind='stable')
            if has_factor_col else col_log.iloc[0:0]
        )

        if not offset_log.empty and not factor_log.empty:
            st.warning(
                f'Kalibratielog voor kolom "{col}" bevat zowel Offset- als '
                f'Factor-rijen - kalibratie voor deze kolom wordt overgeslagen '
                f'(ruwe waarden getoond) tot dit in de Kalibraties-sheet is opgelost.'
            )
            continue

        if not factor_log.empty:
            corrections = pd.Series(1.0, index=df.index)
            for _, entry in factor_log.iterrows():
                entry_date_local = tz.localize(entry['Datum'].normalize())
                corrections.loc[local_date >= entry_date_local] = float(entry['Factor'])
            df[col] = df[col] * corrections
        elif not offset_log.empty:
            scale = CALIBRATION_OFFSET_SCALE.get(col, 1)
            corrections = pd.Series(0.0, index=df.index)
            for _, entry in offset_log.iterrows():
                entry_date_local = tz.localize(entry['Datum'].normalize())
                corrections.loc[local_date >= entry_date_local] = float(entry['Offset']) * scale
            df[col] = df[col] + corrections

    return df


def tidy_google_sheet_df(google_sheet_df, discharge_curve, num_batteries=1, voltage_col='voltage_bat'):
    df = google_sheet_df.copy()
    #formatting
    df['received_at'] =pd.to_datetime(df['received_at'], utc=True).dt.floor('s').dt.floor('s')

    # Apply any logged sensor calibrations before anything else derives from
    # these columns (e.g. the noise clamp below, or heat index elsewhere).
    df = apply_calibration_offsets(df)

    #enriching the data
    df['received_at_td_seconds'] = df['received_at'].diff().dt.total_seconds() #td stands for time difference
    df['received_at_td_minutes'] = df['received_at_td_seconds']/60
    now = pd.Timestamp.now(tz='UTC')
    df['seconds_since_now'] = (now - df['received_at']).dt.total_seconds()
    # Vectorised equivalent of calculate_stage_of_charge() (interp + int truncation); NaN stays NaN.
    curve_sorted = discharge_curve.sort_values('voltage')
    df['battery_percentage'] = np.trunc(np.interp(
        df[voltage_col] / num_batteries,
        curve_sorted['voltage'].values,
        curve_sorted['stage_of_charge'].values,
    ))
    df.loc[df[voltage_col].isna(), 'battery_percentage'] = np.nan

    # Sensor noise shows up as tiny non-zero readings at night; treat anything below 1 as 0.
    for col in ('light_intensity_avg', 'light_intensity_max', 'light_intensity_min'):
        if col in df.columns:
            df.loc[df[col] < 1, col] = 0

    return df

def show_last_datapoint_caption(df):
    """Renders 'Last datapoint on: ...' (Europe/Brussels local time) as a caption."""
    last_datapoint = df['received_at'].max()
    if pd.notna(last_datapoint):
        ts = pd.Timestamp(last_datapoint)
        if ts.tzinfo is None:
            ts = ts.tz_localize('UTC')
        local = ts.tz_convert('Europe/Brussels')
        st.caption(f"Last datapoint on: {local.strftime('%a')} {local.day} {local.strftime('%b')} {local.strftime('%H:%M')}")
    else:
        st.caption("Last datapoint on: N/A")


_DATA_EXPORT_URL = "https://docs.google.com/spreadsheets/d/1yW0NiWeuWjEp08eymjFQ62CqKhSegNa_FXcgl68Kf4Q/export?format=csv&gid=0"
_FULL_REFRESH_S = 6 * 3600  # re-download the whole sheet this often (picks up edited/deleted rows)
_OVERLAP_ROWS = 3           # re-request last known rows; Google returns the WHOLE sheet if range starts past the end


@st.cache_resource
def _raw_store():
    """Process-wide holder for the raw sheet df, so refreshes can be incremental."""
    return {'df': None, 'full_at': 0.0, 'lock': threading.Lock()}


@st.cache_resource
def _excel_job():
    return {'process': None}


def _start_daily_excel():
    """
    history.xlsx once a day, next to history.parquet. Own process: writing takes
    about a minute and would slow the app. Open in Excel -> the export fails,
    the file keeps its old date and the next full download tries again.
    """
    target = os.path.splitext(history.FULL_PATH)[0] + '.xlsx'
    if os.path.exists(target) and date.fromtimestamp(os.path.getmtime(target)) == date.today():
        return
    job = _excel_job()
    if job['process'] is None or job['process'].poll() is not None:
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tools', 'export_excel.py')
        job['process'] = subprocess.Popen([sys.executable, script])


def _fetch_raw_sheet():
    """
    Raw sheet df. Full CSV download (~4s, 12MB) only on first call / every
    _FULL_REFRESH_S; otherwise fetch just the newest rows via the export
    `range` param (~1s) and append. Any hiccup falls back to a full download.
    """
    store = _raw_store()
    with store['lock']:
        df = store['df']
        if df is not None and time.time() - store['full_at'] < _FULL_REFRESH_S:
            try:
                first_row = max(len(df) + 2 - _OVERLAP_ROWS, 2)  # sheet row 1 = header
                new = pd.read_csv(
                    f"{_DATA_EXPORT_URL}&range=A{first_row}:AD",
                    header=None, names=df.columns,
                )
                # If range was past the end Google returns the full sheet incl. header -> bail to full.
                if not (new['received_at'] == 'received_at').any() and len(new) <= 10_000:
                    last_known = pd.to_datetime(df['received_at'].iloc[-1], utc=True)
                    new = new[pd.to_datetime(new['received_at'], utc=True) > last_known]
                    if not new.empty:
                        df = pd.concat([df, new.astype(df.dtypes.to_dict(), errors='ignore')], ignore_index=True)
                        store['df'] = df
                    return df
            except Exception:
                pass
        df = pd.read_csv(_DATA_EXPORT_URL)
        store['df'], store['full_at'] = df, time.time()
        if history.has_full_history():  # only on the PC that holds the archive
            try:
                print(f"sheet backup: {history.merge_into_backup(df)} new rows")
                added = history.sync_full_history(_tidy_backup(history.read(history.BACKUP_PATH)))
                print(f"history.parquet: {added} new rows")
                _start_daily_excel()
            except Exception as e:
                print(f"sheet backup FAILED: {e}")
                st.warning(f"Back-up van de Google Sheet is mislukt: {e}")
        return df


@st.cache_data(ttl=3*60, show_spinner="Data ophalen...")
def get_data(discharge_curve, num_batteries=1, voltage_col='voltage_bat'):
    google_sheet_df = _fetch_raw_sheet()
    df = tidy_google_sheet_df(google_sheet_df, discharge_curve, num_batteries=num_batteries, voltage_col=voltage_col)
    return df

@st.cache_data(ttl=5*60)
def get_forecast_df():
    sheet_id = "1ZMczLO4qHjzeHy8-fJdS5QZ2bOlziQlb_0pUwslPZl0"
    url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv&gid=0"
    df = pd.read_csv(url)
    df['fetched_at'] = pd.to_datetime(df['fetched_at'], utc=True)
    df['forecast_for'] = pd.to_datetime(df['forecast_for'], utc=True)
    # Keep only the rows from the latest fetch batch
    latest_fetch = df['fetched_at'].max()
    df = df[df['fetched_at'] == latest_fetch].copy()
    # Rename to match the x-axis convention used throughout the dashboard
    df = df.rename(columns={'forecast_for': 'received_at'})
    df = df.sort_values('received_at').reset_index(drop=True)
    return df


# Calibrations kept in code (the app can't write to the Kalibraties sheet),
# merged into the sheet log by get_calibration_log() and so shown on the Info
# page too. Same semantics as sheet rows: Offset in display units (hPa for
# pressure), valid from Datum onward, and it REPLACES the previous entry for
# that column (not cumulative) - so Offset here is the new TOTAL.
BUILTIN_CALIBRATIONS = [
    {'Datum': '2026-12-05', 'Kolom': 'bmp_pressure_avg', 'Offset': 4.5,
     'Notitie': 'barometer: +0,4 hPa extra bovenop 4,1 hPa van 2026-06-02 (totaal 4,5 hPa) - vastgelegd in code'},
]


def _with_builtin_calibrations(sheet_log):
    """Sheet log + BUILTIN_CALIBRATIONS. Built-in rows come first so that on
    an identical Datum the sheet row wins (stable sort in apply_calibration_offsets)."""
    builtin = pd.DataFrame(BUILTIN_CALIBRATIONS)
    builtin['Datum'] = pd.to_datetime(builtin['Datum'])
    log = pd.concat([builtin, sheet_log], ignore_index=True)
    return log.sort_values('Datum', kind='stable', na_position='last').reset_index(drop=True)


@st.cache_data(ttl=5 * 60)
def get_calibration_log(sheet_id="1yW0NiWeuWjEp08eymjFQ62CqKhSegNa_FXcgl68Kf4Q", sheet_name="Kalibraties"):
    """
    Reads the manually-maintained "Kalibraties" tab (columns: Datum, Kolom,
    Offset, Notitie, plus an optional Factor column - see
    apply_calibration_offsets()) from the main Google Sheet - a log of when
    each sensor column was calibrated and by how much. The app has no write
    access to Sheets, so this tab is maintained by hand; fetched by sheet
    name (not gid) via the gviz endpoint so it keeps working if the tab gets
    reordered. Returns an empty DataFrame (not an error) if the tab doesn't
    exist yet.

    "Factor" is deliberately left out of expected_cols: it's optional, so a
    sheet that doesn't have that column yet still passes the sanity check
    below and existing Offset-based calibrations keep working.
    """
    expected_cols = ['Datum', 'Kolom', 'Offset', 'Notitie']
    url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={sheet_name}"
    try:
        df = pd.read_csv(url)
    except Exception:
        return _with_builtin_calibrations(pd.DataFrame(columns=expected_cols))
    # If the named tab doesn't exist, Google's gviz endpoint silently falls
    # back to the first sheet instead of erroring - detect that by checking
    # the expected columns are actually present, rather than trusting the
    # request "succeeded".
    if not set(expected_cols).issubset(df.columns):
        return _with_builtin_calibrations(pd.DataFrame(columns=expected_cols))
    df['Datum'] = pd.to_datetime(df['Datum'], errors='coerce')
    if 'Factor' in df.columns:
        df['Factor'] = pd.to_numeric(df['Factor'], errors='coerce')
    return _with_builtin_calibrations(df)


@st.cache_data(ttl=3 * 60)
def get_ventilator_data(channel_id=3393790, field=1, field_name='rpm', results=8000):
    """
    Fetches fan data from the public "Ventilator" ThingSpeak channel and
    shapes it into the same schema used throughout the app (received_at UTC,
    seconds_since_now), so it plugs directly into filter_by_recency(),
    resample_data(), and TimeSeriesDashboardItem without any special-casing.
    """
    url = f"https://api.thingspeak.com/channels/{channel_id}/feeds.json?results={results}"

    last_error = None
    payload = None
    for attempt in range(3):
        try:
            with urlopen(url, timeout=15) as response:
                payload = json.loads(response.read().decode())
            break
        except Exception as e:
            last_error = e
            if attempt < 2:
                time.sleep(1.5)
    if payload is None:
        raise last_error

    feeds = payload.get('feeds') or []
    if not feeds:
        return pd.DataFrame(columns=['received_at', field_name, 'seconds_since_now'])

    df = pd.DataFrame(feeds)
    df['received_at'] = pd.to_datetime(df['created_at'], utc=True)
    df[field_name] = pd.to_numeric(df[f'field{field}'], errors='coerce')
    df = df[['received_at', field_name]].dropna(subset=[field_name])

    now = pd.Timestamp.now(tz='UTC')
    df['seconds_since_now'] = (now - df['received_at']).dt.total_seconds()
    return df.sort_values('received_at').reset_index(drop=True)

def resample_data(df, sum_cols=None, cumulative_cols=None):
    # Ensure the index is datetime for resampling
    df = df.copy()
    df.set_index('received_at', inplace=True)

    # Resolution decision is based purely on the actual span of the data
    # passed in, not on which window label produced it.
    span = df.index.max() - df.index.min() if not df.empty else pd.Timedelta(0)

    # Raw data below 48h: the sensor already reports on a ~5min cadence, so
    # resampling a short window adds cost without adding legibility.
    if span <= pd.Timedelta(hours=48):
        if cumulative_cols:
            for col in cumulative_cols:
                if col in df.columns:
                    target_colname = f"{col}_cumulated"
                    df[target_colname] = df[col].fillna(0).groupby(df.index.tz_convert('Europe/Brussels').date).cumsum()
        return df.reset_index()

    # Define resolution based on the data span, coarsening as the range grows.
    if span <= pd.Timedelta(days=7):
        resample_rate = '30min'
    elif span <= pd.Timedelta(days=30):
        resample_rate = '1h'
    elif span <= pd.Timedelta(days=120):
        resample_rate = '3h'
    elif span <= pd.Timedelta(days=3 * 366):
        resample_rate = '1D'
    else:
        resample_rate = '7D'

    # Validate frequency to catch invalid aliases early.
    to_offset(resample_rate)

    # Days and weeks run from Belgian midnight, not from UTC midnight
    if resample_rate in ('1D', '7D'):
        df.index = df.index.tz_convert('Europe/Brussels')
    
    # Resample numeric columns only, then reset index to keep 'received_at'
    # Default to mean for most variables (temp, humidity, etc.)
    # label='right' labels the bucket with the end of the interval, 
    # which reduces the "offset" perceived in the graphs
    numbers = df.select_dtypes(include=['number'])
    resampled_df = numbers.resample(resample_rate).mean()
    # The light "max" area shows peaks: highest value, also in hourly buckets
    if 'light_intensity_max' in numbers.columns:
        resampled_df['light_intensity_max'] = numbers['light_intensity_max'].resample(resample_rate).max()

    if resample_rate in ('1D', '7D'):
        # A mean of maxima (or of angles) says nothing over a day or week.
        for col in numbers.columns:
            if col.endswith('_max'):
                resampled_df[col] = numbers[col].resample(resample_rate).max()
            elif col.endswith('_min'):
                resampled_df[col] = numbers[col].resample(resample_rate).min()
        if 'wind_direction' in numbers.columns:
            rad = np.deg2rad(numbers['wind_direction'])
            sin = np.sin(rad).resample(resample_rate).mean()
            cos = np.cos(rad).resample(resample_rate).mean()
            resampled_df['wind_direction'] = np.degrees(np.arctan2(sin, cos)) % 360
    
    # Drop empty buckets (NaN rows) to remove "holes" in the line charts
    resampled_df = resampled_df.dropna(how='all')
    
    # Override specific columns with sum if they exist
    if sum_cols:
        for col in sum_cols:
            if col in df.columns:
                resampled_df[col] = df[col].resample(resample_rate).sum()

    # Calculate cumulative values for specific columns
    if cumulative_cols:
        for col in cumulative_cols:
            if col in resampled_df.columns:
                target_colname = f"{col}_cumulated"
                # Group by date so the cumsum resets to 0 at midnight each day
                resampled_df[target_colname] = resampled_df[col].fillna(0).groupby(resampled_df.index.tz_convert('Europe/Brussels').date).cumsum()

    # Averaging already-clamped raw readings can produce small non-zero values
    # again (e.g. a 5min bucket mixing 0s with values just above 1); reapply the clamp.
    for col in ('light_intensity_avg', 'light_intensity_max', 'light_intensity_min'):
        if col in resampled_df.columns:
            resampled_df.loc[resampled_df[col] < 1, col] = 0

    resampled_df.index = resampled_df.index.tz_convert('UTC')
    return resampled_df.reset_index()



def format_timedelta(td):
    if pd.isnull(td):
        return ""

    total_seconds = int(td.total_seconds())

    days, rem = divmod(total_seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, seconds = divmod(rem, 60)

    parts = []
    if days > 0:
        parts.append(f"{days} day" + ("s" if days != 1 else ""))
    if hours > 0:
        parts.append(f"{hours} hour" + ("s" if hours != 1 else ""))
    if minutes > 0:
        parts.append(f"{minutes} minute" + ("s" if minutes != 1 else ""))
    if seconds > 0 and total_seconds < 60:  # only show seconds if < 1 minute
        parts.append(f"{seconds} second" + ("s" if seconds != 1 else ""))

    # join only the non-zero parts, smallest representation possible
    return ", ".join(parts)

def get_last_measurement_string(df):
    last_time = df['received_at'].max()
    now = pd.Timestamp.now(tz='UTC')
    now - last_time
    return format_timedelta(now - last_time)

# Function to load CSS from the 'assets' folder
def load_css(file_path):
    with open(file_path) as f:
        st.markdown(f"<style>{f.read()}</style>", unsafe_allow_html=True)



def draw_histogram(df, metric_name):
    # Ensure we don't have nulls for the main metric
    clean_df = df.dropna(subset=[metric_name])

    st.altair_chart(
        alt.Chart(clean_df, height=200, width=200)
        .mark_bar(binSpacing=0)
        .encode(
            alt.X(
                metric_name,
                type="quantitative",
            ).bin(maxbins=20),
            alt.Y("count()").axis(None),
        )
    )


import base64
import struct

def decode_heltec_payload(b64_string):
    # Decode Base64 to bytes
    data = base64.b64decode(b64_string)
    
    # Check if we have the expected 12 bytes
    if len(data) != 12:
        return f"Error: Expected 12 bytes, got {len(data)}"

    # '>HHHHHH' means: Big Endian, 6 Unsigned Shorts (2 bytes each)
    # Based on your Arduino: Hum(Avg, Min, Max), Temp(Avg, Min, Max)
    vals = struct.unpack('>HHHHHH', data)
    
    return {
        "humidity_avg": vals[0] / 100.0,
        "humidity_min": vals[1] / 100.0,
        "humidity_max": vals[2] / 100.0,
        "temp_avg":     vals[3] / 100.0,
        "temp_min":     vals[4] / 100.0,
        "temp_max":     vals[5] / 100.0
    }

def get_sunrise_sunset(latitude=50.924503, longitude=4.112950):
    city = LocationInfo(
        name="Affligem",
        region="Belgium",
        timezone="Europe/Brussels",
        latitude=latitude,
        longitude=longitude
    )

    s = sun(city.observer, date=date.today(), tzinfo=city.timezone)

    sunrise_str = s["sunrise"].strftime("%H:%M")
    sunset_str = s["sunset"].strftime("%H:%M")

    return sunrise_str, sunset_str


@st.cache_data
def sun_times_year(year, latitude=50.924503, longitude=4.112950):
    """
    One row per day of `year`: sunrise/sunset in Belgian clock time, as decimal
    hours (for plotting) and text, plus day length. 'dag' is noon without time
    zone, so the browser never shifts it to another day.
    """
    city = LocationInfo(name="Affligem", region="Belgium", timezone="Europe/Brussels",
                        latitude=latitude, longitude=longitude)
    rows = []
    day = date(year, 1, 1)
    while day.year == year:
        s = sun(city.observer, date=day, tzinfo=city.timezone)
        up, down = s['sunrise'], s['sunset']
        minutes = round((down - up).total_seconds() / 60)
        rows.append({
            'dag': pd.Timestamp(year, day.month, day.day, 12),
            'Opkomst': up.hour + up.minute / 60 + up.second / 3600,
            'Ondergang': down.hour + down.minute / 60 + down.second / 3600,
            'opkomst_tekst': up.strftime('%H:%M'),
            'ondergang_tekst': down.strftime('%H:%M'),
            'daglengte': f"{minutes // 60}u {minutes % 60:02d}m",
        })
        day += timedelta(days=1)
    return pd.DataFrame(rows)


# Geocentric elevation of the moon's centre at rise/set: parallax (+0.95) minus
# refraction and the moon's radius.
_MOON_HORIZON_DEG = 0.125


def _moon_rise_set(observer, day):
    """
    (rise, set) on the Belgian calendar day `day`, None when it does not happen.
    Own search on the elevation: astral 3.2's moonrise()/moonset() miss events
    shortly after midnight.
    """
    tz = pytz.timezone('Europe/Brussels')
    t, end = (tz.localize(datetime(d.year, d.month, d.day)).astimezone(pytz.UTC)
              for d in (day, day + timedelta(days=1)))
    height = astral_moon.elevation(observer, t) - _MOON_HORIZON_DEG
    found = {}
    while t < end:
        next_t = min(t + timedelta(minutes=10), end)
        next_height = astral_moon.elevation(observer, next_t) - _MOON_HORIZON_DEG
        if (height > 0) != (next_height > 0):
            when = t + (next_t - t) * (height / (height - next_height))
            found.setdefault('rise' if next_height > 0 else 'set', when.astimezone(tz))
        t, height = next_t, next_height
    return found.get('rise'), found.get('set')


def get_moonrise_moonset(latitude=50.924503, longitude=4.112950, day=None):
    """
    Moonrise/moonset for today at the given location, formatted as HH:MM.
    The moon doesn't rise or set on every calendar day (its rise/set drifts
    ~50min later each day): then the next one is given, as "morgen HH:MM".
    """
    day = day or datetime.now(pytz.timezone('Europe/Brussels')).date()  # server may run on UTC
    return _moon_texts(latitude, longitude, day)


@st.cache_data(max_entries=10)  # ~0.1 s to compute, same all day
def _moon_texts(latitude, longitude, day):
    observer = LocationInfo(name="Affligem", region="Belgium", timezone="Europe/Brussels",
                            latitude=latitude, longitude=longitude).observer
    today = _moon_rise_set(observer, day)
    tomorrow = _moon_rise_set(observer, day + timedelta(days=1)) if None in today else (None, None)
    return tuple(
        now.strftime("%H:%M") if now is not None
        else (f"morgen {later:%H:%M}" if later is not None else "--:--")
        for now, later in zip(today, tomorrow)
    )


def get_solar_noon(latitude=50.924503, longitude=4.112950):
    """
    Calculates the exact time of solar noon for the current date.
    """
    city = LocationInfo(
        name="Affligem",
        region="Belgium",
        timezone="Europe/Brussels",
        latitude=latitude,
        longitude=longitude
    )

    # Calculate sun events for today
    s = sun(city.observer, date=date.today(), tzinfo=city.timezone)

    # Extract noon and format it
    # s["noon"] returns a datetime object
    solar_noon_str = s["noon"].strftime("%H:%M")
    
    return solar_noon_str


def get_day_length(latitude=50.924503, longitude=4.112950):
    """
    Day length (sunrise -> sunset) for today, plus change vs yesterday.
    Returns (length_str "Xu YYm", delta_str "+Xm YYs" / "-Xm YYs").
    """
    city = LocationInfo(
        name="Affligem",
        region="Belgium",
        timezone="Europe/Brussels",
        latitude=latitude,
        longitude=longitude
    )

    def _length(d):
        s = sun(city.observer, date=d, tzinfo=city.timezone)
        return s["sunset"] - s["sunrise"]

    today_len = _length(date.today())
    yesterday_len = _length(date.today() - timedelta(days=1))

    total_min = int(round(today_len.total_seconds() / 60))
    length_str = f"{total_min // 60}u {total_min % 60:02d}m"

    delta_s = int(round((today_len - yesterday_len).total_seconds()))
    sign = "+" if delta_s >= 0 else "-"
    delta_str = f"{sign}{abs(delta_s) // 60}m {abs(delta_s) % 60:02d}s"

    return length_str, delta_str


# --- TOA (top-of-atmosphere) solar irradiance -------------------------------
# Spencer (1971) approximations for solar declination and the earth-sun
# distance (eccentricity) correction. This is the theoretical clear-sky
# irradiance with no atmosphere - a reference to compare the actual sensor
# reading against, not a replacement for it.
TOA_SOLAR_CONSTANT = 1361.0  # W/m^2


def _toa_dag_van_jaar(datum):
    return datum.timetuple().tm_yday


def _toa_excentriciteitscorrectie(n):
    gamma = 2 * math.pi * (n - 1) / 365
    return (1.000110
            + 0.034221 * math.cos(gamma)
            + 0.001280 * math.sin(gamma)
            + 0.000719 * math.cos(2 * gamma)
            + 0.000077 * math.sin(2 * gamma))


def _toa_zonsdeclinatie(n):
    gamma = 2 * math.pi * (n - 1) / 365
    return (0.006918
            - 0.399912 * math.cos(gamma)
            + 0.070257 * math.sin(gamma)
            - 0.006758 * math.cos(2 * gamma)
            + 0.000907 * math.sin(2 * gamma)
            - 0.002697 * math.cos(3 * gamma)
            + 0.001480 * math.sin(3 * gamma))


def _toa_tijdsvergelijking(n):
    B = math.radians(360.0 / 364.0 * (n - 81))
    return 9.87 * math.sin(2 * B) - 7.53 * math.cos(B) - 1.5 * math.sin(B)


def _toa_uurhoek(uur_utc, lengtegraad, n):
    EoT = _toa_tijdsvergelijking(n)
    zonnetijd = uur_utc + lengtegraad * 4.0 / 60.0 + EoT / 60.0
    return 15.0 * (zonnetijd - 12.0)


def toa_irradiance(datum_utc, latitude, longitude):
    """
    Instantaneous top-of-atmosphere solar irradiance (W/m^2) for a UTC
    datetime and location. Clear-sky, no-atmosphere theoretical maximum -
    not what the light sensor actually measures.
    """
    n = _toa_dag_van_jaar(datum_utc)
    uur_utc = datum_utc.hour + datum_utc.minute / 60.0 + datum_utc.second / 3600.0

    E0 = _toa_excentriciteitscorrectie(n)
    delta = _toa_zonsdeclinatie(n)
    h = _toa_uurhoek(uur_utc, longitude, n)

    phi = math.radians(latitude)
    h_rad = math.radians(h)
    cos_tz = math.sin(phi) * math.sin(delta) + math.cos(phi) * math.cos(delta) * math.cos(h_rad)
    cos_tz = max(cos_tz, 0.0)

    return TOA_SOLAR_CONSTANT * E0 * cos_tz


def toa_daily_total_wh_per_m2(datum_utc, latitude):
    """
    Closed-form total TOA irradiation (Wh/m^2) for the full day (sunrise to
    sunset) of datum_utc's date, at the given latitude (longitude-independent).
    """
    n = _toa_dag_van_jaar(datum_utc)
    E0 = _toa_excentriciteitscorrectie(n)
    delta = _toa_zonsdeclinatie(n)
    phi = math.radians(latitude)

    tan_product = max(min(math.tan(phi) * math.tan(delta), 1), -1)
    hs = math.acos(-tan_product)

    H0 = (86400 / math.pi) * TOA_SOLAR_CONSTANT * E0 * (
        math.cos(phi) * math.cos(delta) * math.sin(hs) + hs * math.sin(phi) * math.sin(delta)
    )
    return H0 / 3600.0  # J/m^2 per day -> Wh/m^2


def toa_energy_wh_per_m2(start_utc, end_utc, latitude, longitude, step_minutes=5):
    """
    Numerically integrates toa_irradiance() from start_utc to end_utc (both
    tz-aware UTC datetimes) into a total energy per m^2 (Wh), using the same
    rectangle-rule approach as compute_todays_solar_energy.
    """
    if end_utc <= start_utc:
        return 0.0
    total_wh = 0.0
    t = start_utc
    step = timedelta(minutes=step_minutes)
    while t < end_utc:
        total_wh += toa_irradiance(t, latitude, longitude) * (step_minutes / 60)
        t += step
    return total_wh


def get_toa_solar_stats(latitude=50.924503, longitude=4.112950):
    """
    Returns today's TOA solar stats for the given location:
      - toa_now_w_m2: instantaneous TOA irradiance right now
      - toa_daily_total_wh_m2: full-day (sunrise-sunset) TOA total
      - toa_so_far_wh_m2: TOA total integrated from sunrise to now (0 before sunrise)
    """
    tz = pytz.timezone('Europe/Brussels')
    now_local = datetime.now(tz)
    now_utc = now_local.astimezone(pytz.UTC)

    city = LocationInfo(name="Affligem", region="Belgium", timezone="Europe/Brussels",
                         latitude=latitude, longitude=longitude)
    s = sun(city.observer, date=now_local.date(), tzinfo=city.timezone)
    sunrise_utc = s["sunrise"].astimezone(pytz.UTC)

    return {
        'toa_now_w_m2': toa_irradiance(now_utc, latitude, longitude),
        'toa_daily_total_wh_m2': toa_daily_total_wh_per_m2(now_utc, latitude),
        'toa_so_far_wh_m2': toa_energy_wh_per_m2(sunrise_utc, now_utc, latitude, longitude) if now_utc > sunrise_utc else 0.0,
    }


def toa_irradiance_series(timestamps_utc, latitude=50.924503, longitude=4.112950):
    """
    Vectorized convenience wrapper: computes toa_irradiance() for each
    timestamp in a tz-aware (UTC) pandas Series, returning a Series aligned
    to the same index - a smooth theoretical reference curve to compare
    against the actual (cloud/atmosphere-attenuated) sensor reading.
    """
    return timestamps_utc.apply(lambda t: toa_irradiance(t.to_pydatetime(), latitude, longitude))


def calculate_stage_of_charge(discharge_curve, num_batteries, readout_voltage):
    # 1. Calculate voltage per individual cell
    voltage_per_cell = readout_voltage / num_batteries
    
    # 2. Extract columns for readability
    # Ensure they are sorted by voltage for the interpolation to work
    df_sorted = discharge_curve.sort_values('voltage')
    voltages = df_sorted['voltage'].values
    soc_values = df_sorted['stage_of_charge'].values
    
    # 3. Perform linear interpolation
    # np.interp(x_to_find, x_values, y_values)
    soc = np.interp(voltage_per_cell, voltages, soc_values)
    
    return int(soc)

def get_battery_icon_filepath(percentage, image_repo = './', flat = False):
    # 1. Check for NaN or None before doing any math
    if pd.isna(percentage):
        return image_repo + "battery_unknown.png"
    # Ensure percentage is an integer
    p = int(percentage)
    insert = ''
    if flat: 
        insert = '_flat'
    
    if p >= 90:
        return image_repo + f"battery{insert}_full.png"
    elif p >= 70:
        return image_repo + f"battery{insert}_high.png"
    elif p >= 45:
        return image_repo + f"battery{insert}_mid_high.png"
    elif p >= 25:
        return image_repo + f"battery{insert}_low.png"
    elif p >= 10:
        return image_repo + f"battery{insert}_low.png"
    else:
        return image_repo + f"battery{insert}_empty.png"
    


def get_lunation_fraction():
    """
    Position in the lunar cycle, 0 = new moon, 0.5 = full moon, back to 1 = new moon.
    Equals the Moon-Sun elongation / 360 deg, so illumination = (1 - cos(2*pi*f)) / 2
    and waxing = f < 0.5. Uses Meeus (Astronomical Algorithms, ch. 47/48) main
    terms on UTC time - accurate to ~1% illumination, unlike a mean 29.53-day cycle
    (off by up to ~8% and +-14 h) or naive local time. Location-independent.
    """
    now_utc = datetime.now(pytz.utc)
    jd = now_utc.timestamp() / 86400 + 2440587.5
    T = (jd - 2451545.0) / 36525
    d = np.deg2rad
    D = 297.8501921 + 445267.1114034 * T       # mean elongation
    M = 357.5291092 + 35999.0502909 * T        # Sun mean anomaly
    Mp = 134.9633964 + 477198.8675055 * T      # Moon mean anomaly
    elongation = (D
                  + 6.289 * np.sin(d(Mp)) - 2.100 * np.sin(d(M))
                  + 1.274 * np.sin(d(2 * D - Mp)) + 0.658 * np.sin(d(2 * D))
                  + 0.214 * np.sin(d(2 * Mp)) + 0.110 * np.sin(d(D)))
    return (elongation % 360) / 360


def is_moon_waxing(fraction=None):
    """True while the illuminated part grows (new moon -> full moon)."""
    if fraction is None:
        fraction = get_lunation_fraction()
    return fraction < 0.5


def moon_phase_svg_uri(fraction):
    """
    Data-URI SVG of the moon at lunation `fraction` (0..1), northern hemisphere
    (waxing = lit on the right). Drawn from the real phase, so unlike the
    8 fixed PNGs it also matches the illumination % exactly.
    """
    c = np.cos(2 * np.pi * fraction)
    rx = 24 * abs(c)
    waxing = fraction < 0.5
    # lit region = outer half-circle + terminator ellipse arc back to the top
    if waxing:
        outer, sweep = 1, (0 if c > 0 else 1)
    else:
        outer, sweep = 0, (1 if c > 0 else 0)
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">'
        '<circle cx="24" cy="24" r="23" fill="#46556a"/>'
        f'<path d="M24,1 A23,23 0 0 {outer} 24,47 A{rx * 23 / 24:.2f},23 0 0 {sweep} 24,1 Z" fill="#fddf47"/>'
        '<circle cx="24" cy="24" r="23" fill="none" stroke="#46556a" stroke-width="1"/>'
        '</svg>'
    )
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


def get_moonphase_filepath(image_repo = './'):
    lunation = get_lunation_fraction() * 29.530588853
    # round() (not floor/int) so each of the 8 phase buckets is centered on
    # its canonical instant (e.g. "full_moon" spans the ~3.7 days around
    # 100% illumination) instead of starting there - otherwise the days
    # just before an exact full/new moon would show ~100%/~0% illumination
    # under the wrong (waxing/waning) label.
    phase_index = round((lunation / 29.530588853) * 8) % 8

    # Fraction of the disk illuminated, 0% at new moon, 100% at full moon.
    illumination_pct = (1 - np.cos(2 * np.pi * lunation / 29.530588853)) / 2 * 100

    # List matches the order of the lunar cycle
    phases = [
        "new_moon",
        "waxing_crescent",
        "first_quarter",
        "waxing_gibbous",
        "full_moon",
        "waning_gibbous",
        "last_quarter",
        "waning_crescent"
    ]

    # Convert "New Moon" -> "new_moon.png"
    # filename = phase_name.lower().replace(" ", "_") + ".png"
    filepath = os.path.join(image_repo, f"{phases[phase_index]}.png")

    return filepath, phase_index, illumination_pct


_DAY_LENGTH_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">'
    '<g stroke="#f5a623" stroke-width="3" stroke-linecap="round">'
    '<line x1="24" y1="3" x2="24" y2="9"/><line x1="24" y1="39" x2="24" y2="45"/>'
    '<line x1="3" y1="24" x2="9" y2="24"/><line x1="39" y1="24" x2="45" y2="24"/>'
    '<line x1="9.2" y1="9.2" x2="13.4" y2="13.4"/><line x1="34.6" y1="34.6" x2="38.8" y2="38.8"/>'
    '<line x1="9.2" y1="38.8" x2="13.4" y2="34.6"/><line x1="34.6" y1="13.4" x2="38.8" y2="9.2"/>'
    '</g><circle cx="24" cy="24" r="9" fill="#fbbf24"/></svg>'
)


def _img_data_uri(path):
    with open(path, "rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode()


def render_sun_moon_cards_html(asset_path):
    """
    One row of cards: sunrise, highest point, day length, sunset, moonrise,
    moonset, moon phase. Returns a single-line HTML string (multi-line / indented
    HTML gets parsed as a markdown code block by st.markdown).
    """
    sunrise_str, sunset_str = get_sunrise_sunset()
    noon_str = get_solar_noon()
    day_len_str, day_len_delta = get_day_length()
    moonrise_str, moonset_str = get_moonrise_moonset()
    illumination_pct = (1 - np.cos(2 * np.pi * get_lunation_fraction())) / 2 * 100
    moon_pct_str = f"{illumination_pct:.1f}".replace(".", ",") + "%"

    day_len_icon = "data:image/svg+xml;base64," + base64.b64encode(_DAY_LENGTH_SVG.encode()).decode()

    sun_cards = [
        (_img_data_uri(os.path.join(asset_path, "sunrise.png")), "Zon op", sunrise_str, ""),
        (_img_data_uri(os.path.join(asset_path, "solar_noon.png")), "Hoogste punt", noon_str, ""),
        (day_len_icon, "Daglengte", day_len_str, f"{day_len_delta}"),
        (_img_data_uri(os.path.join(asset_path, "sunset.png")), "Zon onder", sunset_str, ""),
    ]
    moon_cards = [
        (_img_data_uri(os.path.join(asset_path, "moonrise.png")), "Maan op", moonrise_str, ""),
        (_img_data_uri(os.path.join(asset_path, "moonset.png")), "Maan onder", moonset_str, ""),
        (moon_phase_svg_uri(get_lunation_fraction()), "Maanfase", moon_pct_str,
         "▲ Toenemend" if is_moon_waxing() else "▼ Afnemend"),
    ]

    css = (
        "<style>"
        ".sm-row{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:0.5rem 0 0.75rem 0;}"
        "@media (max-width:700px){.sm-row{grid-template-columns:repeat(2,1fr);}}"
        ".sm-card{display:flex;align-items:center;gap:14px;padding:14px 16px;background:#ffffff;"
        "border:1px solid #ecebe3;border-radius:12px;box-shadow:0 1px 3px rgba(61,58,42,0.08);}"
        ".sm-card img{width:36px;height:36px;object-fit:contain;flex:none;}"
        ".sm-label{font-size:0.8rem;color:#8a8878;line-height:1.2;}"
        ".sm-value{font-size:1.15rem;font-weight:500;color:#3d3a2a;line-height:1.3;}"
        ".sm-sub{font-size:0.75rem;line-height:1.2;}"
        ".sm-up{color:#2e7d32;}.sm-down{color:#c62828;}.sm-neutral{color:#8a8878;}"
        "</style>"
    )
    def _row(cards):
        inner = "".join(
            f'<div class="sm-card"><img src="{icon}"/>'
            f'<div><div class="sm-label">{label}</div><div class="sm-value">{value}</div>'
            + (f'<div class="sm-sub {"sm-neutral" if sub[0] in "▲▼" else ("sm-up" if sub.startswith("+") else "sm-down")}">{sub}</div>' if sub else "")
            + '</div></div>'
            for icon, label, value, sub in cards
        )
        return f'<div class="sm-row">{inner}</div>'

    # sun on the first row, moon on the second
    return css + _row(sun_cards) + _row(moon_cards)


def plot_data(df, 
              y_variable_colname, 
              x_variable_colname='received_at',
              chart_type='line',
              x_label = None,
              y_label = None):
    """
    df: The dataframe from Snowflake
    y_col: The column name for the values (Y-axis)
    x_col: The column name for the labels (X-axis)
    chart_type: 'line', 'bar', or 'area'
    """
    x_label if x_label else x_variable_colname
    y_label if x_label else y_variable_colname

    # Create a subset of the dataframe for the chart
    chart_df = df[[x_variable_colname, y_variable_colname]].set_index(x_variable_colname)

    if chart_type == 'line':
        return st.line_chart(chart_df, x_label=x_label,y_label=y_label)
    elif chart_type == 'bar':
        return st.bar_chart(chart_df,x_label=x_label,y_label=y_label)
    elif chart_type == 'area':
        return st.area_chart(chart_df,x_label=x_label,y_label=y_label)
    

import altair as alt
import streamlit as st

def plot_data_altair(df, y_variable_colname, x_variable_colname='received_at', 
              chart_type='line', x_label=None, y_label=None, 
              x_limits=None, y_limits=None, show_ticks=True):
    
    # 1. Map the chart type to Altair marks
    if chart_type == 'bar':
        mark = alt.Chart(df).mark_bar()
    elif chart_type == 'area':
        mark = alt.Chart(df).mark_area(opacity=0.5)
    else:
        mark = alt.Chart(df).mark_line()

    # 2. Build the X and Y encoding with logic for labels, limits, and ticks
    x_axis = alt.X(
        f"{x_variable_colname}:T", # :T tells Altair it's a temporal (time) column
        title=x_label if x_label else x_variable_colname,
        scale=alt.Scale(domain=x_limits) if x_limits else alt.Undefined,
        axis=alt.Axis(ticks=show_ticks, labels=show_ticks, format='%H:%M')
    )

    y_axis = alt.Y(
        f"{y_variable_colname}:Q", # :Q stands for Quantitative (numbers)
        title=y_label if y_label else y_variable_colname,
        scale=alt.Scale(domain=y_limits) if y_limits else alt.Undefined,
        axis=alt.Axis(ticks=show_ticks, labels=show_ticks)
    )

    # 3. Combine into a chart object
    chart = mark.encode(x=x_axis, y=y_axis).add_params(
        alt.selection_interval(bind='scales', zoom=False)
    )

    return st.altair_chart(chart, use_container_width=True)


import altair as alt
import streamlit as st


def plot_data_altair_hover(df, y_variable_colname, x_variable_colname='received_at', 
                          chart_type='line', x_label=None, y_label=None, 
                          x_limits=None, y_limits='auto', show_ticks=True):
    
    # 1. HANDLE Y-LIMITS
    if y_limits == 'auto':
        y_min = float(df[y_variable_colname].min())
        y_max = float(df[y_variable_colname].max())
        padding = (y_max - y_min) * 0.1 if y_max != y_min else 1
        y_domain = [y_min - padding, y_max + padding]
    elif isinstance(y_limits, list):
        y_domain = y_limits
    else:
        y_domain = alt.Undefined

    # 2. HANDLE X-LIMITS
    # Ensure we only use x_limits if it's a list/sequence
    x_domain = x_limits if isinstance(x_limits, list) else alt.Undefined

    # 3. Base Chart Encoding
    base = alt.Chart(df).encode(
        x=alt.X(f"{x_variable_colname}:T", 
                title=x_label or x_variable_colname,
                scale=alt.Scale(domain=x_domain),
            axis=alt.Axis(ticks=show_ticks, labels=show_ticks, format='%H:%M')),
        y=alt.Y(f"{y_variable_colname}:Q", 
                title=y_label or y_variable_colname,
                scale=alt.Scale(domain=y_domain, clamp=True),
                axis=alt.Axis(ticks=show_ticks, labels=show_ticks))
    )

    # 4. Define the Mark
    if chart_type == 'bar':
        main_chart = base.mark_bar()
    elif chart_type == 'area':
        main_chart = base.mark_area(opacity=0.5)
    else:
        main_chart = base.mark_line()

    # 5. HOVER INTERACTIVITY
    nearest = alt.selection_point(nearest=True, on='mouseover', 
                                  fields=[x_variable_colname], empty=False)

    selectors = alt.Chart(df).mark_point().encode(
        x=f"{x_variable_colname}:T",
        opacity=alt.value(0),
    ).add_params(nearest)

    rules = alt.Chart(df).mark_rule(color='#A1A6B4').encode(
        x=f"{x_variable_colname}:T",
    ).transform_filter(nearest)

    # To show both X and Y in tooltip, use the base encoding for points
    points = base.mark_point().encode(
        opacity=alt.condition(nearest, alt.value(1), alt.value(0)),
        tooltip=[
            alt.Tooltip(f"{x_variable_colname}:T", title=x_label or "Time", format='%Y-%m-%d %H:%M'),
            alt.Tooltip(f"{y_variable_colname}:Q", title=y_label or "Value", format='.2f')
        ]
    )

    # 6. Layer and Return
    layered_chart = alt.layer(
        main_chart, selectors, points, rules
    ).properties(width='container').add_params(
        alt.selection_interval(bind='scales', zoom=False)
    )

    return st.altair_chart(layered_chart, use_container_width=True)


def get_day_boundaries(timestamps, x_col='received_at'):
    """Returns a one-column DataFrame of UTC timestamps marking each Europe/Brussels
    local midnight strictly inside the span of `timestamps` (a UTC-aware Series).
    Empty if the span doesn't cross a local midnight, so callers can skip drawing
    day-separator lines entirely for single-day ranges."""
    timestamps = timestamps.dropna()
    if timestamps.empty:
        return pd.DataFrame({x_col: []})

    tz = pytz.timezone('Europe/Brussels')
    ts_min, ts_max = timestamps.min(), timestamps.max()
    local_min, local_max = ts_min.tz_convert(tz), ts_max.tz_convert(tz)

    if local_min.date() == local_max.date() or (local_max - local_min).days > 45:
        return pd.DataFrame({x_col: []})

    boundaries = []
    day = local_min.date() + timedelta(days=1)
    while day <= local_max.date():
        midnight_utc = tz.localize(datetime.combine(day, datetime.min.time())).astimezone(pytz.UTC)
        if ts_min < midnight_utc < ts_max:
            boundaries.append(midnight_utc)
        day += timedelta(days=1)

    return pd.DataFrame({x_col: pd.to_datetime(boundaries, utc=True)})


# Show only the date (no time) on ticks that land on local midnight; every
# other tick shows just the time. Keeps multi-day axes readable without
# cluttering single-day axes with a repeated date.
DATE_AT_MIDNIGHT_LABEL_EXPR = (
    "(hours(datum.value) == 0 && minutes(datum.value) == 0) "
    "? timeFormat(datum.value, '%d %b') : timeFormat(datum.value, '%H:%M')"
)


def day_boundary_chart(day_boundaries_df, x_col='received_at'):
    """Builds the dashed grey vertical rule layer for day boundaries, or None if empty."""
    if day_boundaries_df.empty:
        return None
    return alt.Chart(day_boundaries_df).mark_rule(
        color='#D1D5DB', strokeDash=[2, 2], opacity=0.7, strokeWidth=3.5
    ).encode(x=alt.X(f"{x_col}:T"))


def local_time_str(ts):
    """Formats a (tz-aware or naive UTC) timestamp as HH:MM in Europe/Brussels time."""
    ts = pd.Timestamp(ts)
    if ts.tzinfo is None:
        ts = ts.tz_localize('UTC')
    return ts.tz_convert('Europe/Brussels').strftime('%H:%M')


def local_datetime_str(ts):
    """Formats a (tz-aware or naive UTC) timestamp as 'D Mon HH:MM' in Europe/Brussels time."""
    ts = pd.Timestamp(ts)
    if ts.tzinfo is None:
        ts = ts.tz_localize('UTC')
    local = ts.tz_convert('Europe/Brussels')
    return f"{local.day} {local.strftime('%b %H:%M')}"


class TimeSeriesDashboardItem:
    """
    Represent a metric card with an associated time-series plot.
    Highly configurable for multiple Y-variables, specialized labels, and custom colors.
    """
    def __init__(self, metric_title, unit, y_col_main, 
                 y_col_main_label=None, main_color='#1f77b4'):
        self.metric_title = metric_title
        self.unit = unit
        self.y_col_main = y_col_main
        self.y_col_main_label = y_col_main_label or metric_title
        self.main_color = main_color
        
        # Lists for extra configuration
        self.extra_y_series = [] # List of dicts: {'col': str, 'label': str, 'color': str}

    def add_extra_series(self, col_name, label=None, color=None):
        self.extra_y_series.append({
            'col': col_name,
            'label': label or col_name,
            'color': color # If None, Altair default
        })
        return self # Allow chaining

    def _prepare_data(self, df, x_col):
        # 1. Collect all columns and their intended labels
        cols = [self.y_col_main] + [s['col'] for s in self.extra_y_series]
        labels = [self.y_col_main_label] + [s['label'] for s in self.extra_y_series]
        colors = [self.main_color] + [s['color'] for s in self.extra_y_series if s['color']]
        
        # 2. Rename and Melt for Altair
        df_plot = df[ [x_col] + cols ].copy()
        rename_dict = {self.y_col_main: self.y_col_main_label}
        for s in self.extra_y_series:
            rename_dict[s['col']] = s['label']
        
        df_plot = df_plot.rename(columns=rename_dict)
        melted = df_plot.melt(id_vars=[x_col], value_vars=labels,
                             var_name='Variable', value_name='Value')
        return melted, labels, colors

    def plot(self, df, x_col='received_at', height=280, chart_type='line', y_label=None, y_limits=None, format=".1f", show_dots=False, prediction_df=None, prediction_col=None, y_tick_labels=None, min_max_df=None, min_col=None, max_col=None, show_metric=True, compare_val=None, compare_label=None, window_label=None, extra_controls=None, show_max_line=True, max_line_col=None, max_line_label="max", show_min_line=False, min_line_col=None, min_line_label="min", extra_metric_caption=None, current_val=None, metric_extra=None):
        if df.empty:
            st.warning(f"No data for {self.metric_title}")
            return

        if show_metric:
            col1, col2 = st.columns([1, 2])
            # current_val, when given, is the true latest sensor reading from
            # the full unfiltered data - df here may be resampled/time-range-
            # filtered, whose last row isn't necessarily "now".
            latest_val = current_val if current_val is not None else df[self.y_col_main].iloc[-1]
            with col1:
                st.metric(self.metric_title, f"{latest_val:{format}} {self.unit}")

                if compare_val is not None and pd.notna(compare_val):
                    delta = latest_val - compare_val
                    arrow = "▲" if delta > 0 else ("▼" if delta < 0 else "▶")
                    arrow_color = "#16A34A" if delta > 0 else ("#DC2626" if delta < 0 else "#6B7280")
                    st.caption(
                        f"{compare_label or 'change'} {delta:+{format}}{self.unit} "
                        f"<span style='color:{arrow_color}'>{arrow}</span>",
                        unsafe_allow_html=True
                    )

                if extra_metric_caption:
                    captions = [extra_metric_caption] if isinstance(extra_metric_caption, str) else extra_metric_caption
                    for caption in captions:
                        st.caption(caption, unsafe_allow_html=True)

                # Extra widget under the card, gets the shown value
                if metric_extra is not None:
                    metric_extra(latest_val)
        else:
            col2 = st.container()

        with col2:
            if extra_controls is not None:
                extra_controls()

            melted_df, labels, colors = self._prepare_data(df, x_col)

            # All NaN (old periods without this sensor): axis domain would be
            # [NaN, NaN], browser can't parse that JSON.
            if not y_limits and melted_df['Value'].isna().all():
                st.info("Geen metingen in deze periode.")
                return

            # 1. Base Encoding
            # Calculate Y-axis domain
            if y_limits:
                y_domain = y_limits
            else:
                y_min = float(melted_df['Value'].min())
                y_max = float(melted_df['Value'].max())
                if prediction_df is not None and prediction_col is not None and not prediction_df.empty:
                    y_min = min(y_min, float(prediction_df[prediction_col].min()))
                    y_max = max(y_max, float(prediction_df[prediction_col].max()))
                # Also widen the domain for the raw (unresampled) reference-line
                # values, so a spike smoothed away by resampling doesn't clamp
                # the max/min line (and its label) off the visible chart.
                if min_max_df is not None and not min_max_df.empty:
                    if max_col and max_col in min_max_df:
                        y_max = max(y_max, float(min_max_df[max_col].max()))
                    if min_col and min_col in min_max_df:
                        y_min = min(y_min, float(min_max_df[min_col].min()))
                padding = (y_max - y_min) * 0.1 if y_max != y_min else 1
                y_domain = [y_min - padding, y_max + padding]

            color_scale = alt.Undefined
            if any(colors):
                # Only apply custom scale if colors are provided
                color_scale = alt.Scale(domain=labels, range=colors)

            if y_tick_labels:
                tick_values = list(y_tick_labels.keys())
                label_expr = ' : '.join([f"datum.value === {v} ? '{l}'" for v, l in y_tick_labels.items()]) + " : ''"
                y_encoding = alt.Y("Value:Q", title=y_label or self.unit,
                                   scale=alt.Scale(domain=y_domain, clamp=True),
                                   axis=alt.Axis(values=tick_values, labelExpr=label_expr))
            else:
                y_encoding = alt.Y("Value:Q", title=y_label or self.unit,
                                   scale=alt.Scale(domain=y_domain, clamp=True))

            base = alt.Chart(melted_df).encode(
                x=alt.X(f"{x_col}:T", title=None, axis=alt.Axis(labelExpr=DATE_AT_MIDNIGHT_LABEL_EXPR)),
                y=y_encoding,
                color=alt.Color("Variable:N", 
                                scale=color_scale,
                                title=None, # Remove the "Variable" title from legend
                                legend=alt.Legend(
                                    orient="bottom",
                                    symbolType='stroke', # Use a line/stroke instead of a dot
                                    symbolStrokeWidth=3
                                ) if len(labels) > 1 else None)
            )

            # 2. Mark Type
            if chart_type == 'area':
                main_mark = base.mark_area(opacity=0.4, point=show_dots)
            elif chart_type == 'scatter':
                main_mark = base.mark_point(size=18, filled=True)
            else:
                main_mark = base.mark_line(strokeWidth=2, point=show_dots)

            # 3. Interactivity (The Snapping Hover)
            nearest = alt.selection_point(on='mouseover', nearest=True, fields=[x_col], 
                                          encodings=['x'], empty=False)

            # Build the multiline tooltip list (Show ALL variables in one box)
            tooltip_list = [alt.Tooltip(f"{x_col}:T", title="Time", format='%d %b %H:%M')]
            # Add main series
            tooltip_list.append(alt.Tooltip(f"{self.y_col_main}:Q", title=self.y_col_main_label, format='.2f'))
            # Add extra series values
            for s in self.extra_y_series:
                tooltip_list.append(alt.Tooltip(f"{s['col']}:Q", title=s['label'], format='.2f'))

            # Invisible selectors for better mouse target
            # Note: We use the original 'df' here to have access to all columns at once
            selectors = alt.Chart(df).mark_rule().encode(
                x=f"{x_col}:T",
                opacity=alt.value(0),
                tooltip=tooltip_list
            ).add_params(nearest)

            # Horizontal line for hover
            rules = alt.Chart(melted_df).mark_rule(color='#A1A6B4', strokeDash=[4,4]).encode(
                x=f"{x_col}:T",
            ).transform_filter(nearest)

            # Points appearing on the line(s)
            points = base.mark_point(size=30).encode(
                opacity=alt.condition(nearest, alt.value(1), alt.value(0))
            )

            day_lines = day_boundary_chart(get_day_boundaries(df[x_col]), x_col)

            # Full-width horizontal reference line through the main series' peak,
            # labeled with the max value just above it. Sourced from min_max_df
            # (raw, unresampled data) when available, so the line agrees with the
            # min/max caption in the metric column instead of a resampled mean.
            if show_max_line and min_max_df is not None and not min_max_df.empty and max_col and min_max_df[max_col].notna().any():
                main_max_idx = min_max_df[max_col].idxmax()
                main_max = min_max_df.loc[main_max_idx, max_col]
                main_max_time = min_max_df.loc[main_max_idx, x_col]
            elif show_max_line and df[max_line_col or self.y_col_main].notna().any():
                max_series = df[max_line_col or self.y_col_main]
                main_max_idx = max_series.idxmax()
                main_max = max_series.loc[main_max_idx] if pd.notna(main_max_idx) else None
                main_max_time = df.loc[main_max_idx, x_col] if pd.notna(main_max_idx) else None
            else:
                main_max = None
                main_max_time = None
            max_line = None
            max_label = None
            if pd.notna(main_max):
                max_line_df = pd.DataFrame({'y': [main_max]})
                max_line = alt.Chart(max_line_df).mark_rule(
                    color='#EF4444', strokeDash=[4, 4], strokeWidth=1, opacity=0.6
                ).encode(y=alt.Y('y:Q', scale=alt.Scale(domain=y_domain, clamp=True)))

                max_label_text = f"{max_line_label} {main_max:{format}}{self.unit}"
                if pd.notna(main_max_time):
                    max_label_text += f" at {local_datetime_str(main_max_time)}"

                max_label_df = pd.DataFrame({
                    x_col: [df[x_col].min()],
                    'y': [main_max],
                    'label': [max_label_text],
                })
                max_label = alt.Chart(max_label_df).mark_text(
                    align='left', baseline='bottom', dy=-2, color='#EF4444', fontSize=11
                ).encode(
                    x=alt.X(f"{x_col}:T"),
                    y=alt.Y('y:Q', scale=alt.Scale(domain=y_domain, clamp=True)),
                    text='label:N'
                )

            # Full-width horizontal reference line through the main series' trough,
            # labeled with the min value just below it. Sourced from min_max_df
            # (raw, unresampled data) when available, so the line agrees with the
            # min/max caption in the metric column instead of a resampled mean.
            if show_min_line and min_max_df is not None and not min_max_df.empty and min_col and min_max_df[min_col].notna().any():
                main_min_idx = min_max_df[min_col].idxmin()
                main_min = min_max_df.loc[main_min_idx, min_col]
                main_min_time = min_max_df.loc[main_min_idx, x_col]
            elif show_min_line and df[min_line_col or self.y_col_main].notna().any():
                min_series = df[min_line_col or self.y_col_main]
                main_min_idx = min_series.idxmin()
                main_min = min_series.loc[main_min_idx] if pd.notna(main_min_idx) else None
                main_min_time = df.loc[main_min_idx, x_col] if pd.notna(main_min_idx) else None
            else:
                main_min = None
                main_min_time = None
            min_line = None
            min_label = None
            if pd.notna(main_min):
                min_line_df = pd.DataFrame({'y': [main_min]})
                min_line = alt.Chart(min_line_df).mark_rule(
                    color='#3B82F6', strokeDash=[4, 4], strokeWidth=1, opacity=0.6
                ).encode(y=alt.Y('y:Q', scale=alt.Scale(domain=y_domain, clamp=True)))

                min_label_text = f"{min_line_label} {main_min:{format}}{self.unit}"
                if pd.notna(main_min_time):
                    min_label_text += f" at {local_datetime_str(main_min_time)}"

                min_label_df = pd.DataFrame({
                    x_col: [df[x_col].min()],
                    'y': [main_min],
                    'label': [min_label_text],
                })
                min_label = alt.Chart(min_label_df).mark_text(
                    align='left', baseline='top', dy=2, color='#3B82F6', fontSize=11
                ).encode(
                    x=alt.X(f"{x_col}:T"),
                    y=alt.Y('y:Q', scale=alt.Scale(domain=y_domain, clamp=True)),
                    text='label:N'
                )

            layers = (
                ([day_lines] if day_lines is not None else [])
                + ([max_line, max_label] if max_line is not None else [])
                + ([min_line, min_label] if min_line is not None else [])
                + [main_mark, selectors, rules, points]
            )

            if prediction_df is not None and prediction_col is not None and not prediction_df.empty:
                pred_line = alt.Chart(prediction_df).mark_line(
                    strokeWidth=2, strokeDash=[6, 3], opacity=0.8, color='#F97316'
                ).encode(
                    x=alt.X(f"{x_col}:T", title=None, axis=alt.Axis(labelExpr=DATE_AT_MIDNIGHT_LABEL_EXPR)),
                    y=alt.Y(f"{prediction_col}:Q",
                            scale=alt.Scale(domain=y_domain, clamp=True)),
                    tooltip=[
                        alt.Tooltip(f"{x_col}:T", title="Forecast time", format='%d %b %H:%M'),
                        alt.Tooltip(f"{prediction_col}:Q", title="Forecast", format='.1f'),
                    ]
                )
                layers.append(pred_line)

            chart = alt.layer(*layers).properties(
                width='container', height=height
            ).add_params(
                alt.selection_interval(bind='scales', zoom=False)
            )

            st.altair_chart(chart, use_container_width=True)


# Fixed categorical slot order (blue, aqua, yellow, green, violet, red) so a
# variable keeps its color regardless of which other series are toggled on.
OVERLAY_SERIES_COLORS = {
    'sht_temperature_avg': '#2a78d6',
    'sht_humidity_avg': '#1baf7a',
    'bmp_pressure_avg': '#eda100',
    'light_intensity_avg': '#008300',
    'wind_speed_kmh_avg': '#4a3aa7',
    'rain_mm': '#e34948',
    'wind_speed_kmh_max': '#e87ba4',
    'wind_direction': '#eb6834',
}


def _prepare_overlay_melted(df, series_config, x_col='received_at'):
    """
    Shared normalization step for the overlay chart and its zoom dialog:
    indexes each configured series to 0-100% of its own min-max range
    within `df`. Returns (melted_long_df, color_scale), or (None, None) if
    there's nothing to plot.
    """
    long_rows = []
    for s in series_config:
        col = s['col']
        if col not in df.columns:
            continue
        series = df[col]
        col_min, col_max = series.min(), series.max()
        span = col_max - col_min
        if pd.isna(span) or span == 0:
            normalized = pd.Series(50.0, index=series.index)
        else:
            normalized = (series - col_min) / span * 100

        long_rows.append(pd.DataFrame({
            x_col: df[x_col],
            'Variable': s['label'],
            'Normalized': normalized,
            'ChartType': s.get('chart_type', 'line'),
        }))

    if not long_rows:
        return None, None

    melted = pd.concat(long_rows, ignore_index=True)
    color_scale = alt.Scale(
        domain=[s['label'] for s in series_config],
        range=[s['color'] for s in series_config],
    )
    return melted, color_scale


def plot_normalized_overlay(df, series_config, x_col='received_at', height=420):
    """
    Overlays multiple differently-scaled series on one chart by indexing each to
    0-100% of its own min-max range within `df`. Only the line's vertical
    position is normalized; the tooltip and legend still show real values/units,
    since the normalized percentage alone isn't meaningful.

    series_config: list of dicts with keys 'col', 'label', 'unit', 'color', 'format'.
    """
    if df.empty or not series_config:
        return None

    melted, color_scale = _prepare_overlay_melted(df, series_config, x_col)
    if melted is None:
        return None

    x_encoding = alt.X(f"{x_col}:T", title=None, axis=alt.Axis(labelExpr=DATE_AT_MIDNIGHT_LABEL_EXPR))
    y_encoding = alt.Y("Normalized:Q", title="Genormaliseerd (0-100%)",
                        scale=alt.Scale(domain=[0, 100], clamp=True),
                        axis=alt.Axis(values=[0, 50, 100]))
    color_encoding = alt.Color("Variable:N", scale=color_scale, title=None,
                                legend=alt.Legend(orient="bottom", symbolType='stroke', symbolStrokeWidth=3))

    # Most series are connected lines; series flagged chart_type='scatter'
    # (e.g. wind direction, where a connected line is misleading) render as
    # standalone points instead.
    line_data = melted[melted['ChartType'] != 'scatter']
    point_data = melted[melted['ChartType'] == 'scatter']

    main_layers = []
    if not line_data.empty:
        main_layers.append(
            alt.Chart(line_data).mark_line(strokeWidth=2).encode(x=x_encoding, y=y_encoding, color=color_encoding)
        )
    if not point_data.empty:
        main_layers.append(
            alt.Chart(point_data).mark_point(size=18, filled=True).encode(x=x_encoding, y=y_encoding, color=color_encoding)
        )

    nearest = alt.selection_point(on='mouseover', nearest=True, fields=[x_col],
                                  encodings=['x'], empty=False)

    # Tooltip is built off the original wide df so hovering shows every
    # enabled series' real value (with unit) together in one box.
    tooltip_list = [alt.Tooltip(f"{x_col}:T", title="Time", format='%d %b %H:%M')]
    for s in series_config:
        if s['col'] in df.columns:
            tooltip_list.append(
                alt.Tooltip(f"{s['col']}:Q", title=f"{s['label']} ({s.get('unit', '')})",
                            format=s.get('format', '.2f'))
            )

    selectors = alt.Chart(df).mark_rule().encode(
        x=f"{x_col}:T",
        opacity=alt.value(0),
        tooltip=tooltip_list,
    ).add_params(nearest)

    rules = alt.Chart(melted).mark_rule(color='#A1A6B4', strokeDash=[4, 4]).encode(
        x=f"{x_col}:T",
    ).transform_filter(nearest)

    hover_points = alt.Chart(melted).mark_point(size=30).encode(
        x=x_encoding, y=y_encoding, color=color_encoding,
        opacity=alt.condition(nearest, alt.value(1), alt.value(0))
    )

    day_lines = day_boundary_chart(get_day_boundaries(df[x_col]), x_col)
    layers = ([day_lines] if day_lines is not None else []) + main_layers + [selectors, rules, hover_points]

    return alt.layer(*layers).properties(width='container', height=height).add_params(
        alt.selection_interval(bind='scales', zoom=False)
    )


def render_overlay_zoom_dialog(df, series_config, x_col='received_at', button_label="🔍 Expand"):
    """
    Same "Expand button -> two-panel brush-to-zoom" pattern as
    TimeSeriesDashboardItem.render_zoom_dialog(), adapted for the
    normalized multi-series overlay chart: a detail view on top (zoomable
    via the brush below) and a full-range overview strip with the brush
    selection, both using the same normalized values/colors as the main
    overlay chart.
    """
    if df.empty or not series_config:
        return

    melted, color_scale = _prepare_overlay_melted(df, series_config, x_col)
    if melted is None:
        return

    @st.dialog("Overlay", width="large")
    def _zoom_dialog():
        line_data = melted[melted['ChartType'] != 'scatter']
        point_data = melted[melted['ChartType'] == 'scatter']

        brush = alt.selection_interval(encodings=['x'])

        base = alt.Chart(melted).encode(
            y=alt.Y("Normalized:Q", title="Genormaliseerd (0-100%)",
                    scale=alt.Scale(domain=[0, 100], clamp=True)),
            color=alt.Color("Variable:N", scale=color_scale, title=None,
                             legend=alt.Legend(orient="bottom", symbolType='stroke', symbolStrokeWidth=3)),
        )
        base_line = alt.Chart(line_data).encode(
            y=alt.Y("Normalized:Q", scale=alt.Scale(domain=[0, 100], clamp=True)),
            color=alt.Color("Variable:N", scale=color_scale, title=None,
                             legend=alt.Legend(orient="bottom", symbolType='stroke', symbolStrokeWidth=3)),
        )
        base_point = alt.Chart(point_data).encode(
            y=alt.Y("Normalized:Q", scale=alt.Scale(domain=[0, 100], clamp=True)),
            color=alt.Color("Variable:N", scale=color_scale, title=None),
        )

        detail_x = alt.X(f"{x_col}:T", title=None, scale=alt.Scale(domain=brush))

        detail_layers = []
        if not line_data.empty:
            detail_layers.append(base_line.mark_line(strokeWidth=2).encode(x=detail_x))
        if not point_data.empty:
            detail_layers.append(base_point.mark_point(size=18, filled=True).encode(x=detail_x))

        # Snap-to-nearest-x hover with one combined tooltip for every enabled
        # series, same pattern as the main overlay chart - without this,
        # hovering over the dialog's detail panel shows nothing at all.
        nearest = alt.selection_point(on='mouseover', nearest=True, fields=[x_col],
                                      encodings=['x'], empty=False)

        tooltip_list = [alt.Tooltip(f"{x_col}:T", title="Time", format='%d %b %H:%M')]
        for s in series_config:
            if s['col'] in df.columns:
                tooltip_list.append(
                    alt.Tooltip(f"{s['col']}:Q", title=f"{s['label']} ({s.get('unit', '')})",
                                format=s.get('format', '.2f'))
                )

        detail_selectors = alt.Chart(df).mark_rule().encode(
            x=detail_x, opacity=alt.value(0), tooltip=tooltip_list,
        ).add_params(nearest)

        detail_hover_rule = alt.Chart(melted).mark_rule(color='#A1A6B4', strokeDash=[4, 4]).encode(
            x=detail_x,
        ).transform_filter(nearest)

        detail_hover_points = base.mark_point(size=30).encode(
            x=detail_x, opacity=alt.condition(nearest, alt.value(1), alt.value(0))
        )

        detail_layers += [detail_selectors, detail_hover_rule, detail_hover_points]
        detail = alt.layer(*detail_layers).properties(width='container', height=350)

        overview_layers = []
        if not line_data.empty:
            overview_layers.append(base_line.mark_line(strokeWidth=1).encode(
                x=alt.X(f"{x_col}:T", title=None)
            ))
        if not point_data.empty:
            overview_layers.append(base_point.mark_point(size=8, filled=True).encode(
                x=alt.X(f"{x_col}:T", title=None)
            ))
        overview = alt.layer(*overview_layers).properties(
            width='container', height=80
        ).add_params(brush)

        st.altair_chart(alt.vconcat(detail, overview), use_container_width=True)
        st.caption("Sleep een rechthoek in de onderste strook om in te zoomen op de bovenste grafiek.")

    if st.button(button_label, key="overlay_zoom_dialog_btn"):
        _zoom_dialog()


import math

def render_pressure_gauge(value_hpa):
    """Barometer gauge, same on Today and Grafieken. Red marker = sea-level standard."""
    return render_analog_gauge(
        value_hpa, min_val=970, max_val=1056, unit="hPa",
        tick_values=[970, 980, 990, 1000, 1010, 1020, 1030, 1040, 1050],
        marker_value=1013.25, marker_color="#DC2626",
        width=300, height=225
    )


def render_analog_gauge(value, min_val, max_val, unit="", step=10, label_every=2,
                         track_color="#DBEAFE", fill_color="#2563EB",
                         needle_color="#3d3a2a", muted_color="#898781",
                         width=320, height=240, gradient_colors=None, tick_values=None,
                         marker_value=None, marker_color="#3d3a2a",
                         marker2_value=None, marker2_color="#16A34A"):
    """
    Renders a semi-circular analog gauge (barometer-style) as an SVG string.
    value is clamped to [min_val, max_val] for the needle/arc; the raw value is
    still shown as text so an out-of-range reading is visible, not hidden.

    gradient_colors: optional (start_hex, end_hex) tuple. When given, both the
    track and the fill arc are painted with a left-to-right gradient between
    those colors instead of flat track_color/fill_color - e.g. blue (cold) at
    min_val to red (hot) at max_val, so the arc itself encodes where on the
    scale a reading sits, not just the needle.

    tick_values: optional explicit list of tick values (need not be evenly
    spaced) - overrides the uniform step/label_every tick generation, with
    every listed value labeled.

    marker_value / marker2_value: optional values to mark with a small
    triangle just outside the arc, independent of tick_values - e.g. a
    reference threshold (like standard sea-level pressure) that stays
    marked even if its number isn't shown as a tick label.
    """
    if value is None or pd.isna(value):
        return ""

    clamped = min(max(value, min_val), max_val)
    frac = (clamped - min_val) / (max_val - min_val)

    scale = width / 320
    cx, cy, r = width / 2, 150 * scale, 100 * scale
    stroke_w = 20 * scale

    def point(angle_deg, radius):
        rad = math.radians(angle_deg)
        return cx + radius * math.cos(rad), cy - radius * math.sin(rad)

    def arc_path(start_deg, end_deg, radius):
        x1, y1 = point(start_deg, radius)
        x2, y2 = point(end_deg, radius)
        large_arc = 1 if abs(start_deg - end_deg) > 180 else 0
        return f"M {x1:.2f} {y1:.2f} A {radius:.2f} {radius:.2f} 0 {large_arc} 1 {x2:.2f} {y2:.2f}"

    track_path = arc_path(180, 0, r)
    value_angle = 180 - frac * 180
    fill_path = arc_path(180, value_angle, r)

    gradient_defs = ""
    if gradient_colors is not None:
        gradient_id = f"gauge-grad-{uuid.uuid4().hex[:8]}"
        gx1, gy1 = point(180, r)
        gx2, gy2 = point(0, r)
        gradient_defs = (
            f'<defs><linearGradient id="{gradient_id}" gradientUnits="userSpaceOnUse" '
            f'x1="{gx1:.2f}" y1="{gy1:.2f}" x2="{gx2:.2f}" y2="{gy2:.2f}">'
            f'<stop offset="0%" stop-color="{gradient_colors[0]}"/>'
            f'<stop offset="100%" stop-color="{gradient_colors[1]}"/>'
            f'</linearGradient></defs>'
        )
        track_color = f"url(#{gradient_id})"
        fill_color = f"url(#{gradient_id})"

    # Ticks + selective labels. tick_values (explicit, possibly unevenly
    # spaced list) takes priority; otherwise fall back to a uniform step,
    # labeling every `label_every`-th tick to avoid clutter.
    ticks_svg = []
    if tick_values is not None:
        tick_list = [(v, True) for v in tick_values]
    else:
        n_ticks = int(round((max_val - min_val) / step)) + 1
        tick_list = [(min_val + i * step, i % label_every == 0) for i in range(n_ticks)]

    for tick_val, show_label in tick_list:
        angle = 180 - ((tick_val - min_val) / (max_val - min_val)) * 180
        x1, y1 = point(angle, r + stroke_w / 2 + 2 * scale)
        x2, y2 = point(angle, r + stroke_w / 2 + 10 * scale)
        ticks_svg.append(
            f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
            f'stroke="{muted_color}" stroke-width="{1.5 * scale:.2f}"/>'
        )
        if show_label:
            lx, ly = point(angle, r + stroke_w / 2 + 22 * scale)
            ticks_svg.append(
                f'<text x="{lx:.2f}" y="{ly:.2f}" font-size="{11 * scale:.2f}" fill="{muted_color}" '
                f'text-anchor="middle" dominant-baseline="middle" '
                f'font-family="system-ui, sans-serif">{tick_val:g}</text>'
            )

    # Optional reference-threshold marker: a small triangle pointing at the
    # arc, independent of tick_values - stays put even if that value isn't
    # shown as a numbered tick.
    def _marker_triangle(marker_val, color):
        if marker_val is None or not (min_val <= marker_val <= max_val):
            return ""
        marker_angle = 180 - ((marker_val - min_val) / (max_val - min_val)) * 180
        apex_x, apex_y = point(marker_angle, r + stroke_w / 2 + 1 * scale)
        base_x, base_y = point(marker_angle, r + stroke_w / 2 + 9 * scale)
        mdx, mdy = apex_x - base_x, apex_y - base_y
        mseg_len = math.hypot(mdx, mdy) or 1.0
        mux, muy = mdx / mseg_len, mdy / mseg_len
        mperp_x, mperp_y = -muy, mux
        marker_half_w = 4 * scale
        mleft_x, mleft_y = base_x + mperp_x * marker_half_w, base_y + mperp_y * marker_half_w
        mright_x, mright_y = base_x - mperp_x * marker_half_w, base_y - mperp_y * marker_half_w
        return (
            f'<polygon points="{apex_x:.2f},{apex_y:.2f} {mleft_x:.2f},{mleft_y:.2f} {mright_x:.2f},{mright_y:.2f}" '
            f'fill="{color}"/>'
        )

    marker_svg = _marker_triangle(marker_value, marker_color) + _marker_triangle(marker2_value, marker2_color)

    # Needle (drawn as a tapered arrow/dart shape rather than a plain line).
    # Reaches the outer edge of the color band (the arc is stroked around r
    # with width stroke_w, so its outer edge sits at r + stroke_w/2).
    needle_len = r + stroke_w / 2
    nx, ny = point(value_angle, needle_len)

    dx, dy = nx - cx, ny - cy
    seg_len = math.hypot(dx, dy) or 1.0
    ux, uy = dx / seg_len, dy / seg_len
    perp_x, perp_y = -uy, ux
    needle_half_w = 4 * scale
    base_lx, base_ly = cx + perp_x * needle_half_w, cy + perp_y * needle_half_w
    base_rx, base_ry = cx - perp_x * needle_half_w, cy - perp_y * needle_half_w

    track_opacity = 0.3 if gradient_colors is not None else 1

    return f'''
<div style="display:flex; justify-content:flex-start;">
<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}"
     style="width:100%; max-width:{width}px; height:auto; display:block;"
     xmlns="http://www.w3.org/2000/svg" role="img"
     aria-label="Gauge, current value {value:.1f} {unit}">
  {gradient_defs}
  <path d="{track_path}" fill="none" stroke="{track_color}" stroke-width="{stroke_w}" stroke-linecap="butt" stroke-opacity="{track_opacity}"/>
  <path d="{fill_path}" fill="none" stroke="{fill_color}" stroke-width="{stroke_w}" stroke-linecap="butt"/>
  {''.join(ticks_svg)}
  {marker_svg}
  <polygon points="{base_lx:.2f},{base_ly:.2f} {nx:.2f},{ny:.2f} {base_rx:.2f},{base_ry:.2f}" fill="{needle_color}"/>
  <circle cx="{cx}" cy="{cy}" r="{7 * scale:.2f}" fill="{needle_color}"/>
  <text x="{cx}" y="{cy + 42 * scale}" font-size="{30 * scale:.2f}" font-weight="600" fill="{needle_color}"
        text-anchor="middle" font-family="system-ui, sans-serif">{value:.1f}</text>
  <text x="{cx}" y="{cy + 62 * scale}" font-size="{13 * scale:.2f}" fill="{muted_color}"
        text-anchor="middle" font-family="system-ui, sans-serif">{unit}</text>
</svg>
</div>
'''


def render_thermometer(value, min_val=-10, max_val=40, unit="°C", width=70, height=168,
                        tube_color="#E5E7EB", fill_color="#DC2626", text_color="#3d3a2a"):
    """
    Renders a vertical thermometer (bulb + tube) as an SVG string.
    value is clamped to [min_val, max_val] for the fill level; the raw value is
    still shown as text so an out-of-range reading is visible, not hidden.
    """
    if value is None or pd.isna(value):
        return ""

    clamped = min(max(value, min_val), max_val)
    frac = (clamped - min_val) / (max_val - min_val)

    scale = height / 168
    tube_r = 8 * scale
    bulb_r = 14 * scale
    cx = width / 2
    bulb_cy = height - 34 * scale
    tube_top_y = 15 * scale
    tube_bottom_y = bulb_cy - bulb_r * 0.4
    tube_height = tube_bottom_y - tube_top_y
    fill_height = tube_height * frac
    fill_top_y = tube_bottom_y - fill_height
    text_y = bulb_cy + bulb_r + 14 * scale

    return f'''
<div style="display:flex; justify-content:center;">
<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}"
     xmlns="http://www.w3.org/2000/svg" role="img"
     aria-label="Thermometer, current value {value:.1f} {unit}">
  <rect x="{cx - tube_r:.2f}" y="{tube_top_y:.2f}" width="{2 * tube_r:.2f}" height="{tube_height:.2f}"
        rx="{tube_r:.2f}" fill="{tube_color}"/>
  <rect x="{cx - tube_r:.2f}" y="{fill_top_y:.2f}" width="{2 * tube_r:.2f}" height="{fill_height:.2f}"
        rx="{tube_r:.2f}" fill="{fill_color}"/>
  <circle cx="{cx:.2f}" cy="{bulb_cy:.2f}" r="{bulb_r:.2f}" fill="{fill_color}"/>
  <text x="{cx:.2f}" y="{text_y:.2f}" font-size="{13 * scale:.2f}" fill="{text_color}"
        text-anchor="middle" font-family="system-ui, sans-serif">{value:.1f}{unit}</text>
</svg>
</div>
'''


def render_measuring_cylinder(value, min_val=0, max_val=20, unit="mm", width=90, height=200,
                               tube_color="#E5E7EB", fill_color="#93C5FD",
                               text_color="#3d3a2a", muted_color="#898781", step=5):
    """
    Renders a vertical measuring-cylinder / rain-gauge (graduated tube, no
    bulb) as an SVG string. value is clamped to [min_val, max_val] for the
    fill level; the raw value is still shown as text so an out-of-range
    reading is visible, not hidden.
    """
    if value is None or pd.isna(value):
        return ""

    clamped = min(max(value, min_val), max_val)
    frac = (clamped - min_val) / (max_val - min_val)

    scale = height / 200
    tube_w = 50 * scale
    cx = width / 2
    tube_top_y = 15 * scale
    tube_bottom_y = height - 40 * scale
    tube_height = tube_bottom_y - tube_top_y
    fill_height = tube_height * frac
    fill_top_y = tube_bottom_y - fill_height
    text_y = height - 15 * scale
    corner_r = 4 * scale

    n_ticks = int(round((max_val - min_val) / step)) + 1
    ticks_svg = []
    for i in range(n_ticks):
        tick_val = min_val + i * step
        tick_frac = (tick_val - min_val) / (max_val - min_val)
        y = tube_bottom_y - tube_height * tick_frac
        ticks_svg.append(
            f'<line x1="{cx - tube_w / 2:.2f}" y1="{y:.2f}" x2="{cx - tube_w / 2 - 6 * scale:.2f}" y2="{y:.2f}" '
            f'stroke="{muted_color}" stroke-width="{1.2 * scale:.2f}"/>'
        )
        ticks_svg.append(
            f'<text x="{cx - tube_w / 2 - 9 * scale:.2f}" y="{y:.2f}" font-size="{10 * scale:.2f}" fill="{muted_color}" '
            f'text-anchor="end" dominant-baseline="middle" font-family="system-ui, sans-serif">{tick_val:g}</text>'
        )

    return f'''
<div style="display:flex; justify-content:center;">
<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}"
     xmlns="http://www.w3.org/2000/svg" role="img"
     aria-label="Measuring cylinder, current value {value:.1f} {unit}">
  <rect x="{cx - tube_w / 2:.2f}" y="{tube_top_y:.2f}" width="{tube_w:.2f}" height="{tube_height:.2f}"
        rx="{corner_r:.2f}" fill="{tube_color}" stroke="{muted_color}" stroke-width="{1 * scale:.2f}"/>
  <rect x="{cx - tube_w / 2:.2f}" y="{fill_top_y:.2f}" width="{tube_w:.2f}" height="{fill_height:.2f}"
        rx="{corner_r:.2f}" fill="{fill_color}"/>
  {''.join(ticks_svg)}
  <text x="{cx:.2f}" y="{text_y:.2f}" font-size="{15 * scale:.2f}" font-weight="600" fill="{text_color}"
        text-anchor="middle" font-family="system-ui, sans-serif">{value:.1f}{unit}</text>
</svg>
</div>
'''


WIND_SPEED_BINS = [0, 5, 10, 15, 20, np.inf]
# Blue (calm) -> red (strong), ColorBrewer 5-class RdYlBu reversed.
WIND_ROSE_COLORS = ['#2c7bb6', '#abd9e9', '#ffffbf', '#fdae61', '#d7191c']


def _speed_bin_labels(speed_bins):
    labels = []
    for lo, hi in zip(speed_bins[:-1], speed_bins[1:]):
        labels.append(f"{lo:.0f}+ km/h" if np.isinf(hi) else f"{lo:.0f}-{hi:.0f} km/h")
    return labels


def render_wind_rose_legend_html(speed_bins=WIND_SPEED_BINS, colors=WIND_ROSE_COLORS):
    """Standalone color-swatch legend for the wind rose, meant for its own column."""
    labels = _speed_bin_labels(speed_bins)
    rows = "".join(
        f'<div style="display:flex; align-items:center; gap:8px; margin-bottom:6px;">'
        f'<span style="width:14px; height:14px; border-radius:3px; background:{color}; display:inline-block;"></span>'
        f'<span style="font-size:13px;">{label}</span>'
        f'</div>'
        for label, color in zip(labels, colors)
    )
    return f'<div style="margin-top:40px;"><b style="font-size:13px;">Wind speed</b><div style="margin-top:8px;">{rows}</div></div>'


def build_wind_rose_data(df, direction_col='wind_direction', speed_col='wind_speed_kmh_avg',
                          n_sectors=16, speed_bins=WIND_SPEED_BINS,
                          gate_col='wind_speed_kmh_max', min_gate_speed=2.0):
    """
    Bins readings into n_sectors compass sectors x speed bands, and returns
    per (sector, speed band) the reading count plus cumulative counts for
    stacking - the inputs a stacked wind rose chart needs.

    A reading is only counted if `gate_col` (the gust/max speed, regardless of
    which column the rose itself displays) is at least `min_gate_speed` - below
    that, the wind vane's direction is effectively noise.
    """
    sector_names = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE',
                     'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW']
    speed_labels = _speed_bin_labels(speed_bins)
    sector_width = 360 / n_sectors

    grid = pd.MultiIndex.from_product([range(n_sectors), speed_labels], names=['sector_idx', 'speed_bin'])
    rose = pd.DataFrame(index=grid).reset_index()
    rose['sector'] = rose['sector_idx'].map(lambda i: sector_names[i])
    center_deg = rose['sector_idx'] * sector_width
    rose['theta_start'] = np.deg2rad(center_deg - sector_width / 2)
    rose['theta_end'] = np.deg2rad(center_deg + sector_width / 2)
    rose['speed_bin'] = pd.Categorical(rose['speed_bin'], categories=speed_labels, ordered=True)

    # Exclude calm/near-calm readings, gated on gust speed rather than the
    # rose's own display column - below min_gate_speed, the wind vane's
    # direction is effectively noise, regardless of avg vs max.
    cols_needed = list(dict.fromkeys([direction_col, speed_col, gate_col]))
    data = df[cols_needed].dropna()
    data = data[data[gate_col] >= min_gate_speed]
    if not data.empty:
        sector_idx = (np.round(data[direction_col] / sector_width) % n_sectors).astype(int)
        speed_bin = pd.cut(data[speed_col], bins=speed_bins, labels=speed_labels, right=False, include_lowest=True)
        counts = data.assign(sector_idx=sector_idx, speed_bin=speed_bin).groupby(['sector_idx', 'speed_bin'], observed=False).size()
        rose = rose.set_index(['sector_idx', 'speed_bin'])
        rose['count'] = counts.reindex(rose.index, fill_value=0).astype(int)
        rose = rose.reset_index()
    else:
        rose['count'] = 0

    rose = rose.sort_values(['sector_idx', 'speed_bin'])
    rose['cum_count'] = rose.groupby('sector_idx')['count'].cumsum()
    rose['cum_count_prev'] = rose['cum_count'] - rose['count']
    return rose.reset_index(drop=True)


def render_wind_rose_chart(rose_df, size=300, speed_bins=WIND_SPEED_BINS):
    """
    Renders a stacked polar wind-rose chart: wedge angle = compass sector,
    wedge radius = cumulative reading count (sqrt-scaled so annulus area
    reflects frequency), color band = wind speed range within that sector.
    """
    if rose_df.empty or rose_df['count'].sum() == 0:
        return None

    speed_labels = _speed_bin_labels(speed_bins)
    max_total = int(rose_df.groupby('sector_idx')['count'].sum().max())
    max_radius = size / 2 - 24
    pos_scale = alt.Scale(domain=[0, size], range=[0, size])

    # Reference rings: 3 evenly spaced count levels, radius uses the same
    # sqrt mapping as the wedges so the rings line up with the stacked data.
    ring_levels = sorted({round(max_total * f) for f in (1 / 3, 2 / 3, 1)} - {0})
    rings_df = pd.DataFrame({'level': ring_levels})
    rings_df['r'] = rings_df['level'].apply(lambda lvl: max_radius * math.sqrt(lvl / max_total))

    rings = alt.Chart(rings_df).mark_arc(fill='#D1D5DB', opacity=0.5).encode(
        x=alt.value(size / 2),
        y=alt.value(size / 2),
        theta=alt.value(0),
        theta2=alt.value(2 * math.pi),
        radius=alt.Radius('r_outer:Q', scale=None),
        radius2=alt.Radius2('r_inner:Q'),
    ).transform_calculate(
        r_outer='datum.r + 1',
        r_inner='max(datum.r - 1, 0)'
    )

    ring_angle = math.radians(45)
    rings_df['label_x'] = size / 2 + rings_df['r'] * math.sin(ring_angle)
    rings_df['label_y'] = size / 2 - rings_df['r'] * math.cos(ring_angle)
    ring_labels = alt.Chart(rings_df).mark_text(fontSize=9, color='#898781', dx=4).encode(
        x=alt.X('label_x:Q', axis=None, scale=pos_scale),
        y=alt.Y('label_y:Q', axis=None, scale=pos_scale),
        text='level:Q'
    )

    wedges = alt.Chart(rose_df).mark_arc(stroke='white', strokeWidth=1, opacity=0.9).encode(
        x=alt.value(size / 2),
        y=alt.value(size / 2),
        theta=alt.Theta('theta_start:Q', scale=None),
        theta2='theta_end:Q',
        radius=alt.Radius('cum_count:Q', scale=alt.Scale(type='sqrt', domain=[0, max_total], range=[0, max_radius])),
        radius2='cum_count_prev:Q',
        color=alt.Color('speed_bin:O', scale=alt.Scale(domain=speed_labels, range=WIND_ROSE_COLORS), legend=None),
        tooltip=[
            alt.Tooltip('sector:N', title='Direction'),
            alt.Tooltip('speed_bin:O', title='Speed range'),
            alt.Tooltip('count:Q', title='Readings'),
        ]
    )

    label_deg = {'N': 0, 'E': 90, 'S': 180, 'W': 270}
    label_r = size / 2 - 10
    labels_df = pd.DataFrame({
        'label': list(label_deg.keys()),
        'x': [size / 2 + label_r * math.sin(math.radians(a)) for a in label_deg.values()],
        'y': [size / 2 - label_r * math.cos(math.radians(a)) for a in label_deg.values()],
    })
    labels = alt.Chart(labels_df).mark_text(fontSize=12, fontWeight='bold', color='#898781').encode(
        x=alt.X('x:Q', axis=None, scale=pos_scale),
        y=alt.Y('y:Q', axis=None, scale=pos_scale),
        text='label:N'
    )

    return alt.layer(rings, wedges, ring_labels, labels).properties(width=size, height=size).configure_view(strokeWidth=0)


def transform_to_radial_cartesian(df, time_col, degree_col):
    """
    Transforms degree data over time into x, y coordinates 
    where time = radius (0 to 1) and degrees = angle.
    """
    # 1. Sort by time to ensure the sequence is correct
    df = df.sort_values(time_col).copy()
    
    # 2. Create the Radius (r)
    # Scales from 0 (first row) to 1 (last row)
    n = len(df)
    if n > 1:
        df['r'] = np.linspace(0, 1, n)
    else:
        df['r'] = 0

    # 3. Convert Degrees to Radians
    # We use (90 - degrees) or simply sin/cos swap to ensure 0 is North
    rad = np.deg2rad(df[degree_col])

    # 4. Calculate X and Y
    # x = r * sin(theta), y = r * cos(theta)
    df['x_radial'] = df['r'] * np.sin(rad)
    df['y_radial'] = df['r'] * np.cos(rad)

    return df[['x_radial', 'y_radial']]


# ---------------------------------------------------------------------------
# Hourly wind chart (avg wind + gusts per hour, direction arrows underneath)
# ---------------------------------------------------------------------------
_COMPASS_NL = ['N', 'NNO', 'NO', 'ONO', 'O', 'OZO', 'ZO', 'ZZO',
               'Z', 'ZZW', 'ZW', 'WZW', 'W', 'WNW', 'NW', 'NNW']


_BUCKET_STEP = {'30m': pd.Timedelta(minutes=30), '1h': pd.Timedelta(hours=1),
                '6h': pd.Timedelta(hours=6), 'D': pd.Timedelta(days=1), 'W': pd.Timedelta(days=7),
                'M': pd.DateOffset(months=1)}
_UTC_BUCKET_KINDS = ('30m', '1h')  # cut in UTC: boundaries equal Brussels, no DST ambiguity


def _wind_bucket_kind(span):
    """Bucket size so the chart keeps at most ~50 points for the selected range."""
    if span <= pd.Timedelta(hours=24):
        return '30m'
    if span <= pd.Timedelta(hours=48):
        return '1h'
    if span <= pd.Timedelta(days=7, hours=1):
        return '6h'
    if span <= pd.Timedelta(days=45):
        return 'D'
    if span <= pd.Timedelta(days=370):
        return 'W'
    return 'M'


def _floor_bucket(ts, kind):
    """Floor a datetime Series to the bucket start (weeks start on Monday)."""
    if kind == '30m':
        return ts.dt.floor('30min')
    if kind == '1h':
        return ts.dt.floor('h')
    if kind == '6h':
        return ts.dt.floor('6h')
    day = ts.dt.normalize()
    if kind == 'M':
        return day - pd.to_timedelta(ts.dt.day - 1, unit='D')
    return day if kind == 'D' else day - pd.to_timedelta(ts.dt.weekday, unit='D')


def build_wind_bucket_data(df, range_start, range_end, min_gust_for_direction=2.0):
    """
    One row per COMPLETE bucket between range_start and range_end (the
    selected time range; the still-running bucket is left out). Bucket size
    follows the span (see _wind_bucket_kind), stored in out.attrs['bucket_kind'].
    Per bucket: avg wind (mean of avg), gust (max of max), and dominant
    direction (speed-weighted circular mean; NaN if calm). Buckets with no
    data stay as NaN rows so the line shows a gap instead of bridging it.
    30-min / 1h buckets are cut in UTC (same boundaries as Brussels, no DST
    ambiguity); coarser buckets in Brussels wall-clock time. Data comes from
    the full df, so the first bucket is complete even if the range starts
    mid-bucket.
    """
    tz = pytz.timezone('Europe/Brussels')
    kind = _wind_bucket_kind(pd.Timestamp(range_end) - pd.Timestamp(range_start))
    step = _BUCKET_STEP[kind]

    cols = ['received_at', 'wind_speed_kmh_avg', 'wind_speed_kmh_max', 'wind_direction']
    work = df[cols].dropna(subset=['received_at']).copy()

    def floor_one(t):
        return _floor_bucket(pd.Series([t]), kind).iloc[0]

    if kind in _UTC_BUCKET_KINDS:
        ts = work['received_at']
        r_start, r_end = pd.Timestamp(range_start), pd.Timestamp(range_end)
        now_t = pd.Timestamp.now(tz='UTC')
    else:
        ts = work['received_at'].dt.tz_convert(tz).dt.tz_localize(None)
        r_start = pd.Timestamp(range_start).tz_convert(tz).tz_localize(None)
        r_end = pd.Timestamp(range_end).tz_convert(tz).tz_localize(None)
        now_t = pd.Timestamp.now(tz=tz).tz_localize(None)

    start_b = floor_one(r_start)
    end_b = min(floor_one(r_end), floor_one(now_t) - step)  # complete buckets only
    if end_b < start_b:
        empty = pd.DataFrame(columns=['i', 'wind', 'gust', 'direction', 'hour_label',
                                      'is_midnight', 'compass', 'show_label'])
        empty.attrs['bucket_kind'] = kind
        return empty
    full_idx = pd.date_range(start_b, end_b, freq='MS' if kind == 'M' else step)

    work['hour'] = _floor_bucket(ts, kind)
    work = work[(work['hour'] >= start_b) & (work['hour'] <= end_b)]

    weight = work['wind_speed_kmh_avg'].fillna(0)
    rad = np.deg2rad(work['wind_direction'])
    work['sin_w'] = weight * np.sin(rad)
    work['cos_w'] = weight * np.cos(rad)
    work['w'] = weight.where(work['wind_direction'].notna(), 0)

    g = work.groupby('hour').agg(
        wind=('wind_speed_kmh_avg', 'mean'),
        gust=('wind_speed_kmh_max', 'max'),
        sin_w=('sin_w', 'sum'), cos_w=('cos_w', 'sum'), w=('w', 'sum'),
    ).reindex(full_idx)

    direction = np.degrees(np.arctan2(g['sin_w'], g['cos_w'])) % 360
    direction = direction.where((g['w'] > 0) & (g['gust'] >= min_gust_for_direction))
    out = pd.DataFrame({
        'i': range(len(g)),
        'wind': g['wind'].values,
        'gust': g['gust'].values,
        'direction': direction.values,
    })
    if kind in ('30m', '1h', '6h'):
        # Label = END of the bucket ("14u" = 13:00-13:59), so the date label
        # at "0u" marks the bucket that closed at midnight. 30-min buckets
        # ending on the half hour are labelled "13:30" (tooltip only).
        end_t = g.index + step
        local = end_t.tz_convert(tz) if kind in _UTC_BUCKET_KINDS else end_t
        out['hour_label'] = [
            f"{t.day}/{t.month}" if (t.hour == 0 and t.minute == 0)
            else (f"{t.hour}u" if t.minute == 0 else f"{t.hour}:{t.minute:02d}")
            for t in local]
        out['is_midnight'] = np.asarray((local.hour == 0) & (local.minute == 0))
    else:  # day / week / month buckets: label = start date of the bucket
        out['hour_label'] = [f"{t.month}/{t.year % 100:02d}" if kind == 'M' else f"{t.day}/{t.month}"
                             for t in g.index]
        out['is_midnight'] = False
    out['compass'] = out['direction'].apply(
        lambda d: _COMPASS_NL[int(round(d / 22.5)) % 16] if pd.notna(d) else None)
    # Thin out x labels when there are many buckets so they don't overlap.
    if kind == '30m':  # x labels only on the full hours
        out['show_label'] = np.asarray(local.minute == 0)
    else:
        label_every = max(1, int(np.ceil(len(out) / 26)))
        out['show_label'] = (out['i'] % label_every) == 0
    out.attrs['bucket_kind'] = kind
    return out


def render_hourly_wind_chart(hourly, height=340):
    """Line chart: avg wind + gusts with value labels; wind arrows (pointing
    downwind; compass letter only in the tooltip) and hour labels below the zero line."""
    n = len(hourly)
    top = float(np.nanmax(hourly['gust'])) if hourly['gust'].notna().any() else 10.0
    ymax = max(10.0, np.ceil(top / 10) * 10)
    u = ymax / 8
    y_arrow, y_hour = -1.0 * u, -1.9 * u
    y_scale = alt.Scale(domain=[-2.6 * u, ymax + 0.6 * u], nice=False)
    x_scale = alt.Scale(domain=[-0.6, n - 0.4])
    step = 5 if ymax <= 20 else 10
    ticks = [float(t) for t in np.arange(0, ymax + 0.1, step)]

    long = hourly.melt(id_vars=['i', 'hour_label'], value_vars=['wind', 'gust'],
                       var_name='series', value_name='value').dropna(subset=['value'])
    long['series'] = long['series'].map({'wind': 'Wind', 'gust': 'Max wind'})
    colors = alt.Scale(domain=['Wind', 'Max wind'], range=['#6FB1EA', '#1E1B6B'])

    x = alt.X('i:Q', scale=x_scale, axis=None)
    # Same axis config on every y-encoding: in a layered chart, axis=None on any
    # layer would suppress the axis for all of them.
    y_axis = alt.Axis(values=ticks, title='km/h', grid=True, gridColor='#E5E7EB',
                      domain=False, ticks=False)
    base = alt.Chart(long)
    lines = base.mark_line(interpolate='monotone', strokeWidth=2.5).encode(
        x=x,
        y=alt.Y('value:Q', scale=y_scale, axis=y_axis),
        color=alt.Color('series:N', scale=colors,
                        legend=alt.Legend(orient='bottom', title=None, symbolType='circle')),
    )
    dense = n > 32  # many buckets: drop value labels, shrink markers
    points = base.mark_point(filled=True, size=20 if dense else 45, opacity=1).encode(
        x=x, y=alt.Y('value:Q', scale=y_scale, axis=y_axis),
        color=alt.Color('series:N', scale=colors, legend=None),
        tooltip=[alt.Tooltip('hour_label:N', title='Periode'),
                 alt.Tooltip('series:N', title=''),
                 alt.Tooltip('value:Q', title='km/h', format='.1f')],
    )

    def value_labels(series, dy):
        return base.transform_filter(alt.datum.series == series).mark_text(
            dy=dy, fontSize=11, fontWeight='bold',
        ).encode(x=x, y=alt.Y('value:Q', scale=y_scale, axis=y_axis),
                 text=alt.Text('value:Q', format='.0f'),
                 color=alt.Color('series:N', scale=colors, legend=None))

    zero = alt.Chart(pd.DataFrame({'y': [0]})).mark_rule(color='#9CA3AF').encode(
        y=alt.Y('y:Q', scale=y_scale, axis=y_axis))

    dir_df = hourly.dropna(subset=['direction']).copy()
    dir_df['angle'] = (dir_df['direction'] + 180) % 360  # arrow points where the wind blows TO
    dir_df['y_arrow'] = y_arrow
    # Dart-shaped arrowhead (tip up at angle 0, notched tail), like KMI-style wind arrows.
    dart = "M0,-1L0.7,0.9L0,0.45L-0.7,0.9Z"
    arrows = alt.Chart(dir_df).mark_point(shape=dart, filled=True, size=90 if dense else 220, color='#374151').encode(
        x=x, y=alt.Y('y_arrow:Q', scale=y_scale, axis=y_axis),
        angle=alt.Angle('angle:Q', scale=alt.Scale(domain=[0, 360], range=[0, 360]), legend=None),
        tooltip=[alt.Tooltip('hour_label:N', title='Periode'),
                 alt.Tooltip('compass:N', title='Richting'),
                 alt.Tooltip('direction:Q', title='Graden', format='.0f')],
    )

    hour_df = hourly[hourly['show_label']].copy()
    hour_df['y_hour'] = y_hour
    hour_df['lbl_color'] = np.where(hour_df['is_midnight'], '#2563EB', '#6B7280')
    hour_labels = alt.Chart(hour_df).mark_text(fontSize=10).encode(
        x=x, y=alt.Y('y_hour:Q', scale=y_scale, axis=y_axis), text='hour_label:N',
        color=alt.Color('lbl_color:N', scale=None, legend=None))

    layers = [lines, zero, points]
    if not dense:
        layers += [value_labels('Max wind', -10), value_labels('Wind', 14)]
    layers += [arrows, hour_labels]
    return alt.layer(*layers).properties(height=height, width='container')