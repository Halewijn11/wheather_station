import streamlit as st
import pandas as pd
import numpy as np
import altair as alt
import utils
import os
import calendar
import pytz
from datetime import datetime
from streamlit_autorefresh import st_autorefresh

st.set_page_config(layout="wide")
st.title("Zon")

# Rerun the page every 6 minutes so it picks up new data as soon as the
# 3-minute get_data() cache (see utils.py) expires, without needing
# a manual refresh.
st_autorefresh(interval=360_000, key="zon_autorefresh")

current_dir = os.path.dirname(__file__)
asset_path = os.path.join(current_dir, "..", "assets")
discharge_csv_path = os.path.join(asset_path, 'LiPo_smooth_discharge_curve.csv')
discharge_curve = pd.read_csv(discharge_csv_path)
df = utils.get_data(discharge_curve)
utils.show_last_datapoint_caption(df)
st.caption("Geschatte zonne-instraling per m², per dag. Zelfde berekening als 'Energie vandaag' op het dashboard.")

tz = pytz.timezone('Europe/Brussels')
now_local = datetime.now(tz)

years = sorted(set(utils.available_years(df, 'light_intensity_avg')) | {now_local.year})
default_year_index = years.index(now_local.year) if now_local.year in years else len(years) - 1

col_year, col_month = st.columns(2)
with col_year:
    selected_year = st.selectbox("Jaar", years, index=default_year_index)
with col_month:
    selected_month = st.selectbox(
        "Maand", list(range(1, 13)),
        format_func=lambda m: calendar.month_name[m],
        index=now_local.month - 1,
    )

daily = utils.compute_daily_solar_energy(
    utils.with_history_month(df, selected_year, selected_month), selected_year, selected_month)
daily = utils.add_clearness_index(daily)
daily_present = daily[daily['has_data']].copy()

if daily_present.empty:
    st.warning("Geen data voor deze maand")
else:
    daily_present['status'] = daily_present['is_partial'].map({True: 'Vandaag (tot nu)', False: 'Volledige dag'})
    daily_present['date_str'] = pd.to_datetime(daily_present['date']).dt.strftime('%d %b')
    daily_present['energy_group'] = 'kWh/m²'
    daily_present['reeks'] = daily_present['status']

    kt_present = daily_present[daily_present['kt_pct'].notna()].copy()
    kt_present['kt_group'] = 'Helderheid %'
    kt_present['reeks'] = 'Helderheidsindex'

    # One shared color scale/field across both layers so they merge into a single legend.
    color_scale = alt.Scale(
        domain=['Volledige dag', 'Vandaag (tot nu)', 'Helderheidsindex'],
        range=['#F59E0B', '#FDE68A', '#64748B'],
    )
    group_scale = alt.Scale(domain=['kWh/m²', 'Helderheid %'])

    energy_bars = alt.Chart(daily_present).mark_bar().encode(
        x=alt.X('day:O', title='Dag', axis=alt.Axis(labelAngle=0)),
        xOffset=alt.XOffset('energy_group:N', scale=group_scale),
        y=alt.Y('kwh_per_m2:Q', title='kWh/m²'),
        color=alt.Color('reeks:N', scale=color_scale, title=None, legend=alt.Legend(orient='bottom')),
        tooltip=[
            alt.Tooltip('date_str:N', title='Datum'),
            alt.Tooltip('kwh_per_m2:Q', title='kWh/m²', format='.2f'),
            alt.Tooltip('mj_per_m2:Q', title='MJ/m²', format='.1f'),
            alt.Tooltip('kt_pct:Q', title='Helderheidsindex', format='.0f'),
        ]
    )

    kt_bars = alt.Chart(kt_present).mark_bar().encode(
        x=alt.X('day:O'),
        xOffset=alt.XOffset('kt_group:N', scale=group_scale),
        y=alt.Y('kt_pct:Q', title='Helderheidsindex (%)', scale=alt.Scale(domain=[0, 100])),
        color=alt.Color('reeks:N', scale=color_scale, legend=None),
        tooltip=[
            alt.Tooltip('date_str:N', title='Datum'),
            alt.Tooltip('kt_pct:Q', title='Helderheidsindex', format='.0f'),
        ]
    )

    chart = alt.layer(energy_bars, kt_bars).resolve_scale(y='independent').properties(width='container', height=350)

    st.altair_chart(chart, use_container_width=True)

    if daily_present['is_partial'].any():
        st.caption("Vandaag is nog niet volledig; de staaf toont de instraling tot nu toe.")

st.subheader(f"Zonsopkomst en -ondergang {selected_year}")

sun_days = utils.sun_times_year(int(selected_year))
sun_melted = sun_days.melt(id_vars=['dag'], value_vars=['Opkomst', 'Ondergang'],
                           var_name='Variable', value_name='Value')

month_names = "['jan','feb','mrt','apr','mei','jun','jul','aug','sep','okt','nov','dec']"
sun_x = alt.X('dag:T', title=None,
              # From midnight 1 Jan, else the 'jan' label falls outside the axis
              scale=alt.Scale(domain=[alt.DateTime(year=int(selected_year), month=1, date=1),
                                      alt.DateTime(year=int(selected_year), month=12, date=31, hours=23)]),
              axis=alt.Axis(tickCount='month', labelExpr=f"{month_names}[month(datum.value)]"))

sun_base = alt.Chart(sun_melted).encode(
    x=sun_x,
    y=alt.Y('Value:Q', title='Uur', scale=alt.Scale(domain=[4, 23]),
            axis=alt.Axis(values=list(range(4, 24, 2)),
                          labelExpr="(datum.value < 10 ? '0' : '') + datum.value + ':00'")),
    color=alt.Color('Variable:N', title=None, legend=alt.Legend(orient='bottom'),
                    scale=alt.Scale(domain=['Opkomst', 'Ondergang'], range=['#F59E0B', '#2563EB'])),
)

sun_near = alt.selection_point(on='mouseover', nearest=True, fields=['dag'],
                               encodings=['x'], empty=False)

sun_selectors = alt.Chart(sun_days).mark_rule().encode(
    x=sun_x,
    opacity=alt.value(0),
    tooltip=[
        alt.Tooltip('dag:T', title='Datum', format='%d/%m/%Y'),
        alt.Tooltip('opkomst_tekst:N', title='Opkomst'),
        alt.Tooltip('ondergang_tekst:N', title='Ondergang'),
        alt.Tooltip('daglengte:N', title='Daglengte'),
    ],
).add_params(sun_near)

sun_rules = alt.Chart(sun_melted).mark_rule(color='#A1A6B4', strokeDash=[4, 4]).encode(
    x=sun_x,
).transform_filter(sun_near)

sun_points = sun_base.mark_point(size=50, filled=True).encode(
    opacity=alt.condition(sun_near, alt.value(1), alt.value(0))
)

st.altair_chart(
    alt.layer(sun_base.mark_line(strokeWidth=2), sun_selectors, sun_rules, sun_points)
    .properties(width='container', height=350),
    use_container_width=True,
)
st.caption("Berekend voor Affligem, in Belgische kloktijd. De sprongen eind maart en eind oktober "
           "zijn het zomer- en winteruur.")

st.subheader("Zon per maand")

light_col = 'light_intensity_avg'
all_data = pd.concat([utils.daily_history_before(df), df], ignore_index=True)
work = all_data.dropna(subset=['received_at', light_col]).copy() if light_col in all_data.columns else pd.DataFrame()

if not work.empty:
    work['local_dt'] = work['received_at'].dt.tz_convert(tz)
    work['year'] = work['local_dt'].dt.year
    work['month'] = work['local_dt'].dt.month
    minutes = work['interval_min'].fillna(5) if 'interval_min' in work.columns else 5
    wh_totals = (work[light_col] * (minutes / 60)).groupby([work['year'], work['month']]).sum()
    monthly_counts = work.groupby(['year', 'month']).size()
    table_years = sorted(work['year'].unique())
else:
    wh_totals = pd.Series(dtype=float)
    monthly_counts = pd.Series(dtype=int)
    table_years = []

months = list(range(1, 13))
month_labels = [calendar.month_abbr[m] for m in months]
current_year, current_month = now_local.year, now_local.month


def cell_kwh(year, month):
    if (year, month) in monthly_counts.index and monthly_counts.loc[(year, month)] > 0:
        wh = wh_totals.loc[(year, month)]
        return (0.0 if pd.isna(wh) else float(wh) / 1000), True
    return 0.0, False


def fmt_kwh(value, partial):
    text = f"{value:.2f}"
    return text + "*" if partial else text


table_rows, value_rows = [], []
for y in table_years:
    row = {"Jaar": y}
    value_row = {"Jaar": y}
    year_total, year_has_data, year_partial = 0.0, False, False
    for m, label in zip(months, month_labels):
        val, present = cell_kwh(y, m)
        is_current = (y == current_year and m == current_month)
        row[label] = fmt_kwh(val, is_current) if present else ""
        value_row[label] = val if present else float("nan")
        if present:
            year_has_data = True
            year_total += val
            if is_current:
                year_partial = True
    row["Totaal"] = fmt_kwh(year_total, year_partial) if year_has_data else ""
    value_row["Totaal"] = float("nan")
    table_rows.append(row)
    value_rows.append(value_row)

# "Gemiddelde" row: per-month average across years. A month counts only when
# (nearly) complete: the running month or a sensor start would pull it down.
MIN_COVERAGE = 0.9
if not work.empty:
    days_with_data = work['local_dt'].dt.day.groupby([work['year'], work['month']]).nunique()


def is_complete(year, month):
    if (year == current_year and month == current_month) or not cell_kwh(year, month)[1]:
        return False
    return days_with_data.loc[(year, month)] >= MIN_COVERAGE * calendar.monthrange(year, month)[1]


avg_row = {"Jaar": "Gemiddelde"}
for m, label in zip(months, month_labels):
    values = [cell_kwh(y, m)[0] for y in table_years if is_complete(y, m)]
    avg_row[label] = fmt_kwh(sum(values) / len(values), False) if values else ""

# Corner cell: average yearly total, only over years with 12 complete months
year_totals = [sum(cell_kwh(y, m)[0] for m in months)
               for y in table_years if all(is_complete(y, m) for m in months)]
avg_row["Totaal"] = fmt_kwh(sum(year_totals) / len(year_totals), False) if year_totals else ""
table_rows.append(avg_row)
value_rows.append({"Jaar": "Gemiddelde", **{label: float("nan") for label in month_labels}, "Totaal": float("nan")})

if not table_years:
    st.info("Geen live sensordata beschikbaar.")
else:
    table_df = pd.DataFrame(table_rows).set_index("Jaar")
    values_df = pd.DataFrame(value_rows).set_index("Jaar")

    # --- Color scale: sequential pale yellow (low) -> dark amber (high) --------
    LIGHT = (254, 243, 199)  # #FEF3C7
    DARK = (180, 83, 9)      # #B45309

    def lerp(c1, c2, t):
        return tuple(a + (b - a) * t for a, b in zip(c1, c2))

    def rgb_to_hex(rgb):
        return "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, round(c))) for c in rgb))

    def value_to_color(v, low, high):
        if high <= low:
            frac = 0.5
        else:
            frac = (v - low) / (high - low)
            frac = max(0.0, min(1.0, frac))
        return rgb_to_hex(lerp(LIGHT, DARK, frac))

    month_cells = values_df.drop(index="Gemiddelde", columns="Totaal")
    data_min = float(month_cells.min().min())
    data_max = float(month_cells.max().max())
    if data_max <= data_min:
        data_max = data_min + 1.0

    low, high = st.slider(
        "Kleurbereik (licht → donker), kWh/m²",
        min_value=float(np.floor(data_min)),
        max_value=float(np.ceil(data_max)),
        value=(float(np.floor(data_min)), float(np.ceil(data_max))),
        step=0.5,
    )

    def style_row(row):
        styles = []
        for col in table_df.columns:
            if row.name == "Gemiddelde" or col == "Totaal":
                styles.append("")
                continue
            v = values_df.loc[row.name, col]
            styles.append("" if pd.isna(v) else f"background-color: {value_to_color(v, low, high)}")
        return styles

    styled = table_df.style.apply(style_row, axis=1)
    table_height = (len(table_df) + 1) * 35 + 3
    st.dataframe(styled, use_container_width=True, height=table_height)
    st.caption("Waarden in kWh/m². * = lopende maand, nog niet volledig. Schatting op basis van de lichtsensor (geen gekalibreerde pyranometer).")
    st.caption(
        "De 'Gemiddelde'-rij toont per maand het gemiddelde over de jaren. Een maand telt mee vanaf 90% "
        "dagen met metingen; de lopende maand telt niet mee. Rechtsonder: gemiddeld jaartotaal van de "
        "jaren met 12 zulke maanden."
    )
